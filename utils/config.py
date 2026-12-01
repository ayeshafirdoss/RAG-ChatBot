"""
Configuration Loader
Reads configuration from config.yaml file
"""

import yaml
import os
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List

# Setup logger
logger = logging.getLogger(__name__)

# Path to config file (using absolute path for production safety)
# config.yaml is now in config/ directory at project root
_PROJECT_ROOT = Path(__file__).parent.parent.resolve()
CONFIG_FILE = _PROJECT_ROOT / "config" / "config.yaml"
SERVERS_FILE = _PROJECT_ROOT / "config" / "servers.yaml"
LIVEKIT_SIP_CONFIG_FILE = _PROJECT_ROOT / "config" / "livekit-sip.yaml"

# Global config cache
_config: Optional[Dict[str, Any]] = None
_servers: Optional[Dict[str, Any]] = None
_livekit_sip_config: Optional[Dict[str, Any]] = None
_root_config_json: Optional[Dict[str, Any]] = None
_env_data_cache: Optional[Dict[str, str]] = None
_servers_env_applied: bool = False

ENV_DATA_FILE = _PROJECT_ROOT / "config" / "env_data.env"


def load_servers_config() -> Dict[str, Any]:
    """
    Load central server endpoints from config/servers.yaml.
    This is the single place to change MySQL / Redis / Mongo / recording IPs.
    """
    global _servers
    if _servers is not None:
        return _servers

    path = SERVERS_FILE.resolve()
    if not path.exists():
        logger.warning("servers.yaml not found at %s — using defaults", path)
        _servers = {}
        return _servers

    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        if not isinstance(data, dict):
            logger.warning("servers.yaml must be a mapping: %s", path)
            _servers = {}
            return _servers
        _servers = data
        logger.info("Server endpoints loaded from %s", path)
        return _servers
    except Exception as exc:
        logger.warning("Failed to load servers.yaml: %s", exc)
        _servers = {}
        return _servers


def get_servers_config() -> Dict[str, Any]:
    return load_servers_config()


def _server_block(name: str) -> Dict[str, Any]:
    cfg = get_servers_config()
    block = cfg.get(name) if isinstance(cfg, dict) else None
    return block if isinstance(block, dict) else {}


def apply_servers_to_environ(*, force: bool = False) -> None:
    """
    Export servers.yaml into process env (without clobbering explicit env).
    Call once at startup so legacy os.environ.get('CALL_DB_HOST') sites work.
    """
    global _servers_env_applied
    if _servers_env_applied and not force:
        return

    mysql = _server_block("mysql")
    sip = _server_block("sip_mysql") or mysql
    redis = _server_block("redis")
    mongo = _server_block("mongodb")
    recording = _server_block("recording")
    livekit = _server_block("livekit")
    public = _server_block("public")

    def _set(key: str, value: Any) -> None:
        if value is None:
            return
        text = str(value).strip()
        if not text:
            return
        # Do not override an already-set environment variable.
        if os.environ.get(key):
            return
        os.environ[key] = text

    if mysql.get("host"):
        _set("CALL_DB_HOST", mysql["host"])
        _set("MYSQL_HOST", mysql["host"])
    if mysql.get("port"):
        _set("CALL_DB_PORT", mysql["port"])
        _set("MYSQL_PORT", mysql["port"])
    if mysql.get("user"):
        _set("CALL_DB_USER", mysql["user"])
        _set("MYSQL_USER", mysql["user"])
    if mysql.get("password"):
        _set("CALL_DB_PASSWORD", mysql["password"])
        _set("MYSQL_PASSWORD", mysql["password"])
    if mysql.get("database"):
        _set("CALL_DB_NAME", mysql["database"])
        _set("MYSQL_DATABASE", mysql["database"])
    if mysql.get("charset"):
        _set("CALL_DB_CHARSET", mysql["charset"])

    if sip.get("host"):
        _set("SIP_DB_HOST", sip["host"])
    if sip.get("port"):
        _set("SIP_DB_PORT", sip["port"])
    if sip.get("user"):
        _set("SIP_DB_USER", sip["user"])
    if sip.get("password"):
        _set("SIP_DB_PASSWORD", sip["password"])
    if sip.get("database"):
        _set("SIP_DB_NAME", sip["database"])

    redis_host = redis.get("host") or "localhost"
    redis_port = int(redis.get("port") or 6379)
    _set("REDIS_HOST", redis_host)
    _set("REDIS_PORT", redis_port)
    _set("REDIS_ADDRESS", f"{redis_host}:{redis_port}")
    if redis.get("db") is not None:
        _set("REDIS_DB", redis["db"])
    if redis.get("password"):
        _set("REDIS_PASSWORD", redis["password"])
    if redis.get("username"):
        _set("REDIS_USERNAME", redis["username"])

    mongo_uri = (mongo.get("uri") or "").strip()
    if not mongo_uri and mongo.get("host"):
        mongo_uri = f"mongodb://{mongo['host']}:{int(mongo.get('port') or 27017)}"
    if mongo_uri:
        _set("MONGO_URI", mongo_uri)
    if mongo.get("database"):
        _set("MONGO_DB_NAME", mongo["database"])
    if mongo.get("collection_prefix"):
        _set("MONGO_COLLECTION_PREFIX", mongo["collection_prefix"])

    if recording.get("host"):
        _set("RECORDING_SERVER_HOST", recording["host"])
        _set("RECORDING_HOST", recording["host"])
    if recording.get("output_dir"):
        _set("EGRESS_OUTPUT_DIR", recording["output_dir"])
    if recording.get("incoming_dir"):
        _set("RECORDINGS_DIR", recording["incoming_dir"])
    # recording.backend: python | egress (default python — no LiveKit egress)
    backend = str(recording.get("backend") or "python").strip().lower()
    if backend in {"egress"}:
        _set("RECORDING_BACKEND", "egress")
    else:
        _set("RECORDING_BACKEND", "python")
    # Master recording switch — servers.yaml wins over stale Incoming/.env.local.
    if "enabled" in recording:
        enabled = _as_config_bool(recording.get("enabled"), True)
        os.environ["ENABLE_RECORDING"] = "1" if enabled else "0"
    # Public URL bases for callbacks / CDR (set in servers.yaml — not in Python).
    recording_public = (
        recording.get("public_base_url")
        or recording.get("url")
        or recording.get("base_url")
        or ""
    )
    if recording_public:
        _set("RECORDING_URL", str(recording_public).rstrip("/"))
    transcript_public = (
        recording.get("transcript_base_url")
        or recording.get("transcript_url")
        or ""
    )
    if transcript_public:
        _set("TRANSCRIPT_URL", str(transcript_public).rstrip("/"))

    if public.get("server_ip"):
        _set("SERVER_IP", public["server_ip"])
    if public.get("domain"):
        _set("DOMAIN", public["domain"])

    lk_host = (livekit.get("host") or "").strip()
    if lk_host:
        http_port = int(livekit.get("http_port") or 7880)
        ws_port = int(livekit.get("ws_port") or http_port)
        _set("LIVEKIT_HTTP_URL", f"http://{lk_host}:{http_port}")
        _set("LIVEKIT_URL", f"ws://{lk_host}:{ws_port}")

    services = _server_block("services")
    if services.get("vendor_urls_endpoint"):
        _set("VENDOR_URLS_ENDPOINT", str(services["vendor_urls_endpoint"]).rstrip("/"))
    if services.get("internal_bot_ws_host"):
        _set("INTERNAL_BOT_WS_HOST", services["internal_bot_ws_host"])
    if services.get("qdrant_url"):
        _set("QDRANT_URL", str(services["qdrant_url"]).rstrip("/"))

    rabbitmq = _server_block("rabbitmq")
    if rabbitmq.get("host"):
        _set("RABBITMQ_HOST", rabbitmq["host"])
    if rabbitmq.get("port") is not None:
        _set("RABBITMQ_PORT", rabbitmq["port"])
    if rabbitmq.get("vhost"):
        _set("RABBITMQ_VHOST", rabbitmq["vhost"])
    if rabbitmq.get("exchange"):
        _set("RABBITMQ_EXCHANGE", rabbitmq["exchange"])
    if rabbitmq.get("username"):
        _set("RABBITMQ_USERNAME", rabbitmq["username"])
    if rabbitmq.get("password") is not None:
        _set("RABBITMQ_PASSWORD", rabbitmq["password"])
    if rabbitmq.get("queue"):
        _set("RABBITMQ_QUEUE", rabbitmq["queue"])

    cpass = _server_block("cpass")
    if cpass.get("base_url"):
        _set("CPASS_BASE_URL", str(cpass["base_url"]).rstrip("/"))

    _servers_env_applied = True
    logger.info(
        "Applied servers.yaml to environ mysql=%s redis=%s:%s mongo=%s recording=%s public_ip=%s",
        mysql.get("host"),
        redis_host,
        redis_port,
        mongo_uri or mongo.get("host"),
        recording.get("host"),
        public.get("server_ip"),
    )


def get_mysql_host() -> str:
    apply_servers_to_environ()
    return (
        os.environ.get("CALL_DB_HOST")
        or _server_block("mysql").get("host")
        or "localhost"
    )


def get_redis_host() -> str:
    apply_servers_to_environ()
    return (
        os.environ.get("REDIS_HOST")
        or _server_block("redis").get("host")
        or "localhost"
    )


def get_redis_port() -> int:
    apply_servers_to_environ()
    raw = os.environ.get("REDIS_PORT") or _server_block("redis").get("port") or 6379
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 6379


def get_mongodb_host() -> str:
    apply_servers_to_environ()
    return (
        os.environ.get("MONGO_HOST")
        or _server_block("mongodb").get("host")
        or "localhost"
    )


def get_recording_server_host() -> str:
    apply_servers_to_environ()
    return (
        os.environ.get("RECORDING_SERVER_HOST")
        or os.environ.get("RECORDING_HOST")
        or _server_block("recording").get("host")
        or "localhost"
    )


def get_public_server_ip() -> str:
    """Public/LAN IP for CDR + callbacks (config/servers.yaml → public.server_ip)."""
    apply_servers_to_environ()
    public = _server_block("public")
    return str(
        os.environ.get("SERVER_IP")
        or public.get("server_ip")
        or ""
    ).strip()


def get_public_domain() -> str:
    """Public domain for CDR + callbacks (config/servers.yaml → public.domain)."""
    apply_servers_to_environ()
    public = _server_block("public")
    return str(
        os.environ.get("DOMAIN")
        or public.get("domain")
        or ""
    ).strip()


def get_vendor_urls_endpoint() -> str:
    """Vendor URL helper base (servers.yaml → services.vendor_urls_endpoint)."""
    apply_servers_to_environ()
    services = _server_block("services")
    return str(
        os.environ.get("VENDOR_URLS_ENDPOINT")
        or services.get("vendor_urls_endpoint")
        or ""
    ).strip().rstrip("/")


def get_internal_bot_ws_host() -> str:
    """Internal bot WS rewrite host (servers.yaml → services.internal_bot_ws_host)."""
    apply_servers_to_environ()
    services = _server_block("services")
    host = str(
        os.environ.get("INTERNAL_BOT_WS_HOST")
        or services.get("internal_bot_ws_host")
        or ""
    ).strip()
    if host:
        return host
    # Same-box default: prefer redis/mysql localhost semantics from servers.yaml.
    return get_redis_host() or get_mysql_host() or "127.0.0.1"


def get_qdrant_url() -> str:
    """Qdrant base URL (servers.yaml → services.qdrant_url)."""
    apply_servers_to_environ()
    services = _server_block("services")
    return str(
        os.environ.get("QDRANT_URL")
        or services.get("qdrant_url")
        or ""
    ).strip().rstrip("/")


def get_rabbitmq_config() -> Dict[str, Any]:
    """CPASS RabbitMQ settings (servers.yaml → rabbitmq.* overlays config.yaml)."""
    apply_servers_to_environ()
    cfg: Dict[str, Any] = {}
    try:
        block = get_config().get("rabbitmq", {}) if isinstance(get_config(), dict) else {}
        if isinstance(block, dict):
            cfg.update(block)
    except Exception:
        pass
    servers = _server_block("rabbitmq")
    for key in ("host", "port", "vhost", "exchange", "username", "password", "queue"):
        if servers.get(key) is not None and str(servers.get(key)).strip() != "":
            cfg[key] = servers[key]
    if os.environ.get("RABBITMQ_HOST"):
        cfg["host"] = os.environ["RABBITMQ_HOST"]
    if os.environ.get("RABBITMQ_PORT"):
        try:
            cfg["port"] = int(os.environ["RABBITMQ_PORT"])
        except ValueError:
            pass
    if os.environ.get("RABBITMQ_VHOST"):
        cfg["vhost"] = os.environ["RABBITMQ_VHOST"]
    if os.environ.get("RABBITMQ_EXCHANGE"):
        cfg["exchange"] = os.environ["RABBITMQ_EXCHANGE"]
    if os.environ.get("RABBITMQ_USERNAME"):
        cfg["username"] = os.environ["RABBITMQ_USERNAME"]
    if os.environ.get("RABBITMQ_PASSWORD") is not None:
        cfg["password"] = os.environ["RABBITMQ_PASSWORD"]
    if os.environ.get("RABBITMQ_QUEUE"):
        cfg["queue"] = os.environ["RABBITMQ_QUEUE"]
    return cfg


def get_cpass_config() -> Dict[str, Any]:
    """CPASS billing API settings (servers.yaml → cpass.* overlays config.yaml)."""
    apply_servers_to_environ()
    cfg: Dict[str, Any] = {}
    try:
        block = get_config().get("cpass", {}) if isinstance(get_config(), dict) else {}
        if isinstance(block, dict):
            cfg.update(block)
    except Exception:
        pass
    servers = _server_block("cpass")
    if servers.get("base_url"):
        cfg["base_url"] = str(servers["base_url"]).rstrip("/")
    voice = servers.get("voicebot")
    if isinstance(voice, dict) and voice:
        cfg_voice = cfg.setdefault("voicebot", {})
        if isinstance(cfg_voice, dict):
            cfg_voice.update(voice)
    if os.environ.get("CPASS_BASE_URL"):
        cfg["base_url"] = os.environ["CPASS_BASE_URL"].rstrip("/")
    return cfg


def get_recording_public_base_url() -> str:
    """Base URL prefixed onto recording paths in status callbacks / CDR.

    Source order:
      1. env RECORDING_URL
      2. servers.yaml recording.public_base_url / url / base_url
      3. http://{recording.host} when host is not localhost
      4. https://{public.domain} when domain is set
    """
    apply_servers_to_environ()
    recording = _server_block("recording")
    for candidate in (
        os.environ.get("RECORDING_URL"),
        recording.get("public_base_url"),
        recording.get("url"),
        recording.get("base_url"),
    ):
        text = str(candidate or "").strip().rstrip("/")
        if text:
            return text

    host = str(recording.get("host") or "").strip()
    if host and host.lower() not in {"localhost", "127.0.0.1", "::1"}:
        return f"http://{host}"

    domain = get_public_domain()
    if domain:
        if domain.startswith("http://") or domain.startswith("https://"):
            return domain.rstrip("/")
        return f"https://{domain}"
    return ""


def get_transcript_public_base_url() -> str:
    """Base URL for transcript links in CDR (servers.yaml recording.transcript_base_url)."""
    apply_servers_to_environ()
    recording = _server_block("recording")
    for candidate in (
        os.environ.get("TRANSCRIPT_URL"),
        recording.get("transcript_base_url"),
        recording.get("transcript_url"),
    ):
        text = str(candidate or "").strip().rstrip("/")
        if text:
            return text
    return get_recording_public_base_url()


def get_recording_incoming_dir() -> str:
    apply_servers_to_environ()
    return (
        os.environ.get("RECORDINGS_DIR")
        or _server_block("recording").get("incoming_dir")
        or str(_PROJECT_ROOT / "Incoming" / "recordings")
    )


def load_config() -> Dict[str, Any]:
    """Load configuration from config.yaml file
    
    Raises:
        FileNotFoundError: If config file doesn't exist
        PermissionError: If config file cannot be read
        yaml.YAMLError: If config file has invalid YAML syntax
        ValueError: If config file is empty or invalid
    """
    global _config
    
    if _config is not None:
        return _config
    
    # Resolve to absolute path
    config_path = CONFIG_FILE.resolve()
    
    # Check if file exists
    if not config_path.exists():
        error_msg = f"Configuration file not found: {config_path}"
        logger.error(error_msg)
        logger.error(f"Current working directory: {os.getcwd()}")
        logger.error(f"Project root: {_PROJECT_ROOT}")
        raise FileNotFoundError(error_msg)
    
    # Check if file is readable
    if not os.access(config_path, os.R_OK):
        error_msg = f"Configuration file is not readable (permission denied): {config_path}"
        logger.error(error_msg)
        raise PermissionError(error_msg)
    
    # Read and parse YAML file
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            _config = yaml.safe_load(f)
        
        # Validate config is not None or empty
        if _config is None:
            error_msg = f"Configuration file is empty: {config_path}"
            logger.error(error_msg)
            raise ValueError(error_msg)
        
        if not isinstance(_config, dict):
            error_msg = f"Configuration file must contain a YAML dictionary: {config_path}"
            logger.error(error_msg)
            raise ValueError(error_msg)

        # Overlay central server IPs, then export to environ for legacy callers.
        try:
            apply_servers_to_environ()
            _overlay_servers_into_config(_config)
        except Exception as exc:
            logger.warning("Could not apply servers.yaml overlay: %s", exc)
        
        logger.info(f"Configuration loaded successfully from: {config_path}")
        return _config
        
    except yaml.YAMLError as e:
        error_msg = f"Invalid YAML syntax in configuration file {config_path}: {e}"
        logger.error(error_msg)
        raise yaml.YAMLError(error_msg) from e
    except Exception as e:
        error_msg = f"Error reading configuration file {config_path}: {e}"
        logger.error(error_msg)
        raise


def _livekit_urls_from_servers() -> tuple[str, str]:
    """Build LiveKit HTTP/WS URLs from config/servers.yaml → livekit.*."""
    livekit = _server_block("livekit")
    host = str(livekit.get("host") or "").strip()
    if not host:
        return "", ""
    http_port = int(livekit.get("http_port") or 7880)
    ws_port = int(livekit.get("ws_port") or http_port)
    return f"http://{host}:{http_port}", f"ws://{host}:{ws_port}"


def _overlay_servers_into_config(config: Dict[str, Any]) -> None:
    """Merge config/servers.yaml hosts into the in-memory config.yaml dict."""
    mysql = _server_block("mysql")
    sip = _server_block("sip_mysql") or mysql
    redis = _server_block("redis")
    mongo = _server_block("mongodb")
    recording = _server_block("recording")
    livekit = _server_block("livekit")

    if mysql:
        db = config.setdefault("database", {})
        if isinstance(db, dict):
            for key in ("host", "port", "user", "password", "database", "charset"):
                if mysql.get(key) is not None:
                    db[key] = mysql[key]

    if sip:
        sip_db = config.setdefault("sip_database", {})
        if isinstance(sip_db, dict):
            for key in ("host", "port", "user", "password", "database", "charset"):
                if sip.get(key) is not None:
                    sip_db[key] = sip[key]

    if redis:
        host = redis.get("host") or "localhost"
        port = int(redis.get("port") or 6379)
        rcfg = config.setdefault("redis", {})
        if isinstance(rcfg, dict):
            rcfg["address"] = f"{host}:{port}"
            rcfg["host"] = host
            rcfg["port"] = port
            if redis.get("db") is not None:
                rcfg["db"] = redis["db"]
            if redis.get("password"):
                rcfg["password"] = redis["password"]
            if redis.get("username"):
                rcfg["username"] = redis["username"]

    if mongo:
        mcfg = config.setdefault("mongodb", {})
        if isinstance(mcfg, dict):
            uri = (mongo.get("uri") or "").strip()
            if not uri and mongo.get("host"):
                uri = f"mongodb://{mongo['host']}:{int(mongo.get('port') or 27017)}"
            if uri:
                mcfg["uri"] = uri
            if mongo.get("database"):
                mcfg["database"] = mongo["database"]
            if mongo.get("collection_prefix"):
                mcfg["collection_prefix"] = mongo["collection_prefix"]

    if recording:
        eg = config.setdefault("egress_recording", {})
        if isinstance(eg, dict):
            if recording.get("output_dir"):
                eg["output_dir"] = recording["output_dir"]
            if recording.get("host"):
                eg["host"] = recording["host"]
            eg["incoming_dir"] = recording.get("incoming_dir") or eg.get("incoming_dir")

    # LiveKit media host: servers.yaml wins over hardcoded config.yaml URLs.
    http_url, ws_url = _livekit_urls_from_servers()
    if http_url or ws_url:
        lk = config.setdefault("livekit", {})
        if isinstance(lk, dict):
            if livekit.get("host"):
                lk["host"] = livekit["host"]
            if livekit.get("http_port") is not None:
                lk["http_port"] = int(livekit.get("http_port") or 7880)
            if livekit.get("ws_port") is not None:
                lk["ws_port"] = int(livekit.get("ws_port") or livekit.get("http_port") or 7880)
            if http_url:
                lk["http_url"] = http_url
            if ws_url:
                lk["ws_url"] = ws_url

    rabbitmq = _server_block("rabbitmq")
    if rabbitmq:
        rq = config.setdefault("rabbitmq", {})
        if isinstance(rq, dict):
            for key in ("host", "port", "vhost", "exchange", "username", "password", "queue"):
                if rabbitmq.get(key) is not None and str(rabbitmq.get(key)).strip() != "":
                    rq[key] = rabbitmq[key]

    cpass = _server_block("cpass")
    if cpass:
        cp = config.setdefault("cpass", {})
        if isinstance(cp, dict):
            if cpass.get("base_url"):
                cp["base_url"] = str(cpass["base_url"]).rstrip("/")
            voice = cpass.get("voicebot")
            if isinstance(voice, dict) and voice:
                cp_voice = cp.setdefault("voicebot", {})
                if isinstance(cp_voice, dict):
                    for key in ("module_id", "service_type_id", "min_balance"):
                        if voice.get(key) is not None:
                            cp_voice[key] = voice[key]


def get_config() -> Dict[str, Any]:
    """Get configuration (loads if not already loaded)"""
    return load_config()


def validate_config_file() -> bool:
    """Validate that config file exists and is readable
    
    Returns:
        bool: True if config file is valid, False otherwise
    """
    try:
        config_path = CONFIG_FILE.resolve()
        
        if not config_path.exists():
            logger.error(f"Config file not found: {config_path}")
            return False
        
        if not os.access(config_path, os.R_OK):
            logger.error(f"Config file not readable: {config_path}")
            return False
        
        # Try to load config to validate YAML syntax
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                yaml.safe_load(f)
        except yaml.YAMLError as e:
            logger.error(f"Invalid YAML in config file: {e}")
            return False
        
        logger.info(f"Config file validation passed: {config_path}")
        return True
        
    except Exception as e:
        logger.error(f"Config file validation failed: {e}")
        return False


def get_livekit_config() -> Dict[str, Any]:
    """Get LiveKit configuration"""
    config = get_config()
    return config.get("livekit", {})


def get_sip_trunk_config() -> Dict[str, Any]:
    """Get SIP trunk configuration"""
    config = get_config()
    return config.get("sip_trunk", {})


def get_sip_transfer_config() -> Dict[str, Any]:
    """Get SIP transfer configuration (optional)."""
    config = get_config()
    return config.get("sip_transfer", {}) if isinstance(config, dict) else {}


def is_sip_transfer_enabled() -> bool:
    cfg = get_sip_transfer_config()
    return bool(cfg.get("enabled", False)) if isinstance(cfg, dict) else False


def get_sip_transfer_mode() -> str:
    cfg = get_sip_transfer_config()
    mode = str(cfg.get("mode", "")).strip().lower() if isinstance(cfg, dict) else ""
    return mode or "refer"


def get_sip_transfer_to() -> str:
    cfg = get_sip_transfer_config()
    return str(cfg.get("transfer_to", "")).strip() if isinstance(cfg, dict) else ""

def get_sip_transfer_trigger_from_did() -> str:
    cfg = get_sip_transfer_config()
    return str(cfg.get("trigger_from_did", "")).strip() if isinstance(cfg, dict) else ""

def get_sip_bridge_destination_did() -> str:
    cfg = get_sip_transfer_config()
    return str(cfg.get("bridge_destination_did", "")).strip() if isinstance(cfg, dict) else ""

def get_sip_bridge_destination_uri() -> str:
    cfg = get_sip_transfer_config()
    return str(cfg.get("bridge_destination_uri", "")).strip() if isinstance(cfg, dict) else ""

def get_sip_bridge_trunk_address() -> str:
    cfg = get_sip_transfer_config()
    return str(cfg.get("bridge_trunk_address", "")).strip() if isinstance(cfg, dict) else ""

def get_sip_bridge_trunk_name() -> str:
    cfg = get_sip_transfer_config()
    return str(cfg.get("bridge_trunk_name", "")).strip() if isinstance(cfg, dict) else ""


def get_sip_transfer_delay_seconds() -> int:
    cfg = get_sip_transfer_config()
    try:
        return int(cfg.get("delay_seconds", 0))
    except Exception:
        return 0


def load_livekit_sip_config() -> Dict[str, Any]:
    """Load livekit-sip.yaml (used for SIP gateway + outbound trunk defaults)."""
    global _livekit_sip_config
    if _livekit_sip_config is not None:
        return _livekit_sip_config

    config_path = LIVEKIT_SIP_CONFIG_FILE.resolve()
    if not config_path.exists():
        _livekit_sip_config = {}
        return _livekit_sip_config

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            data = {}
        _livekit_sip_config = data
        return _livekit_sip_config
    except Exception as e:
        logger.warning(f"Failed to load livekit-sip config from {config_path}: {e}")
        _livekit_sip_config = {}
        return _livekit_sip_config


def get_outbound_trunk_allowed_numbers() -> list[str]:
    """
    Outbound trunk numbers are REQUIRED by some LiveKit server versions.
    Priority:
      1) config/livekit-sip.yaml -> outbound_trunk.allowed_numbers
      2) config/config.yaml -> sip_trunk.numbers (optional if present)
      3) default ["*"]
    """
    # 1) livekit-sip.yaml
    lk_sip = load_livekit_sip_config()
    outbound = lk_sip.get("outbound_trunk", {}) if isinstance(lk_sip, dict) else {}
    allowed = outbound.get("allowed_numbers")
    if isinstance(allowed, list) and any(isinstance(x, str) and x.strip() for x in allowed):
        return [x for x in allowed if isinstance(x, str) and x.strip()]

    # 2) config.yaml
    trunk_cfg = get_sip_trunk_config()
    nums = trunk_cfg.get("numbers") if isinstance(trunk_cfg, dict) else None
    if isinstance(nums, list) and any(isinstance(x, str) and x.strip() for x in nums):
        return [x for x in nums if isinstance(x, str) and x.strip()]

    # 3) fallback
    return ["*"]


def get_api_server_config() -> Dict[str, Any]:
    """Get API server configuration"""
    config = get_config()
    return config.get("api_server", {})


def get_webhook_logger_config() -> Dict[str, Any]:
    """Get webhook logger configuration"""
    config = get_config()
    return config.get("webhook_logger", {})

def get_recording_config() -> Dict[str, Any]:
    """Get recording configuration (optional)."""
    config = get_config()
    return config.get("recording", {}) if isinstance(config, dict) else {}

def is_recording_enabled() -> bool:
    cfg = get_recording_config()
    return bool(cfg.get("enabled", False)) if isinstance(cfg, dict) else False

def get_recording_mode() -> str:
    cfg = get_recording_config()
    mode = str(cfg.get("mode", "separate")).strip().lower() if isinstance(cfg, dict) else "separate"
    return mode if mode in ("separate", "combined", "both") else "separate"


def _load_env_data_file() -> Dict[str, str]:
    """Load key=value pairs from config/env_data.env."""
    global _env_data_cache
    if _env_data_cache is not None:
        return _env_data_cache
    data: Dict[str, str] = {}
    try:
        path = ENV_DATA_FILE.resolve()
        if not path.exists():
            _env_data_cache = {}
            return _env_data_cache
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                data[key.strip()] = value.strip()
    except Exception as e:
        logger.warning(f"Failed to read env_data.env: {e}")
        data = {}
    _env_data_cache = data
    return _env_data_cache


def get_env_data_value(key: str, default: Optional[str] = None) -> Optional[str]:
    """Read a value from env_data.env, falling back to os.environ."""
    val = os.environ.get(key)
    if val is not None:
        return val
    data = _load_env_data_file()
    return data.get(key, default)


def set_env_data_value(key: str, value: str) -> bool:
    """
    Persist a key=value pair into config/env_data.env and update runtime cache.
    If key exists, it is replaced in-place; otherwise appended.
    """
    global _env_data_cache
    try:
        key = str(key or "").strip()
        if not key:
            return False
        value = str(value if value is not None else "").strip()
        path = ENV_DATA_FILE.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)

        lines = []
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                lines = f.readlines()

        updated = False
        out_lines = []
        for raw in lines:
            line = raw.rstrip("\n")
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                k, _ = stripped.split("=", 1)
                if k.strip() == key:
                    out_lines.append(f"{key}={value}\n")
                    updated = True
                    continue
            out_lines.append(raw if raw.endswith("\n") else f"{raw}\n")

        if not updated:
            if out_lines and out_lines[-1].strip():
                out_lines.append("\n")
            out_lines.append(f"{key}={value}\n")

        with open(path, "w", encoding="utf-8") as f:
            f.writelines(out_lines)

        # Make new value effective immediately for this process.
        os.environ[key] = value
        _env_data_cache = None
        _load_env_data_file()
        return True
    except Exception as e:
        logger.warning(f"Failed to write env_data.env key {key}: {e}")
        return False


def reload_servers_config() -> Dict[str, Any]:
    """Drop servers.yaml cache so the next read picks up disk edits."""
    global _servers, _servers_env_applied
    _servers = None
    _servers_env_applied = False
    return load_servers_config()


def get_call_recording_enabled(default: bool = True) -> bool:
    """
    Master call-recording switch.
    Source of truth: config/servers.yaml → recording.enabled
    Fallback: ENABLE_RECORDING in env / env_data.env
    """
    # Re-read so UI / multi-worker see the latest disk value.
    reload_servers_config()
    recording = _server_block("recording")
    if isinstance(recording, dict) and "enabled" in recording:
        return _as_config_bool(recording.get("enabled"), default)
    raw = get_env_data_value("ENABLE_RECORDING", "1" if default else "0")
    return _as_config_bool(raw, default)


def apply_call_recording_from_servers() -> bool:
    """
    Force os.environ['ENABLE_RECORDING'] from servers.yaml recording.enabled.
    Call after dotenv so Incoming/.env.local cannot silently disable recording.
    """
    enabled = get_call_recording_enabled(True)
    os.environ["ENABLE_RECORDING"] = "1" if enabled else "0"
    return enabled


def set_servers_recording_enabled(enabled: bool) -> bool:
    """
    Persist recording.enabled in config/servers.yaml (install SSOT).
    Also syncs ENABLE_RECORDING into env_data.env and this process environ.
    Preserves surrounding comments via line-based edit.
    """
    global _servers, _servers_env_applied
    try:
        path = SERVERS_FILE.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        value = "true" if enabled else "false"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        lines = text.splitlines(keepends=True) if text else []

        in_recording = False
        found = False
        out_lines: List[str] = []
        for raw in lines:
            # Top-level key (no leading whitespace)
            if raw and not raw[0].isspace() and not raw.lstrip().startswith("#"):
                stripped = raw.strip()
                in_recording = stripped.startswith("recording:")
                out_lines.append(raw)
                continue

            if in_recording and raw.lstrip().startswith("enabled:"):
                indent = raw[: len(raw) - len(raw.lstrip())]
                comment = ""
                if "#" in raw:
                    comment = "  #" + raw.split("#", 1)[1].rstrip("\n")
                nl = "\n" if raw.endswith("\n") else ""
                out_lines.append(f"{indent}enabled: {value}{comment}{nl}")
                found = True
                continue

            out_lines.append(raw)

        if not found:
            # Insert enabled under recording: or append a recording block.
            inserted = False
            final: List[str] = []
            for raw in out_lines:
                final.append(raw)
                if (
                    not inserted
                    and raw
                    and not raw[0].isspace()
                    and raw.strip().startswith("recording:")
                ):
                    final.append(
                        f"  enabled: {value}                 # true|false — single switch for call recording\n"
                    )
                    inserted = True
            if not inserted:
                if final and not final[-1].endswith("\n"):
                    final[-1] = final[-1] + "\n"
                if final and final[-1].strip():
                    final.append("\n")
                final.append("recording:\n")
                final.append(f"  enabled: {value}\n")
            out_lines = final

        with open(path, "w", encoding="utf-8") as handle:
            handle.writelines(out_lines)

        os.environ["ENABLE_RECORDING"] = "1" if enabled else "0"
        _servers = None
        _servers_env_applied = False
        try:
            set_env_data_value("ENABLE_RECORDING", "1" if enabled else "0")
        except Exception:
            pass
        return True
    except Exception as e:
        logger.warning("Failed to write servers.yaml recording.enabled: %s", e)
        return False


def get_recording_dir() -> str:
    cfg = get_recording_config()
    return str(cfg.get("dir", "/var/www/html/livekit/logs/recordings")).strip() if isinstance(cfg, dict) else "/var/www/html/livekit/logs/recordings"


def get_egress_recording_config() -> Dict[str, Any]:
    """Get egress recording configuration (optional)."""
    config = get_config()
    return config.get("egress_recording", {}) if isinstance(config, dict) else {}

def get_egress_recording_mode() -> str:
    """
    Recording mode for Egress:
      - separate: write *_sip.<ext> and *_bot.<ext>
      - combined: write *_combined.<ext> (mixed after call ends, best-effort)
      - both: write separate + combined
    """
    cfg = get_egress_recording_config()
    mode = str(cfg.get("mode", "separate")).strip().lower() if isinstance(cfg, dict) else "separate"
    return mode if mode in ("separate", "combined", "both") else "separate"


def is_egress_recording_enabled() -> bool:
    cfg = get_egress_recording_config()
    return bool(cfg.get("enabled", False)) if isinstance(cfg, dict) else False


def get_egress_recording_output_dir() -> str:
    apply_servers_to_environ()
    env = (os.environ.get("EGRESS_OUTPUT_DIR") or "").strip()
    if env:
        return env
    rec = _server_block("recording")
    if rec.get("output_dir"):
        return str(rec["output_dir"]).strip()
    cfg = get_egress_recording_config()
    return str(cfg.get("output_dir", "/var/www/html/livekit/recordings")).strip() if isinstance(cfg, dict) else "/var/www/html/livekit/recordings"


def get_egress_recording_file_type() -> str:
    cfg = get_egress_recording_config()
    ft = str(cfg.get("file_type", "MP4")).strip().upper() if isinstance(cfg, dict) else "MP4"
    return ft if ft in ("MP4", "OGG", "MP3") else "MP4"


# Convenience functions for common values
def get_livekit_host() -> str:
    """LiveKit media host from config/servers.yaml → livekit.host (or derived from URLs)."""
    apply_servers_to_environ()
    host = str(_server_block("livekit").get("host") or "").strip()
    if host:
        return host
    cfg_host = str(get_livekit_config().get("host") or "").strip()
    if cfg_host:
        return cfg_host
    for candidate in (
        os.environ.get("LIVEKIT_HTTP_URL"),
        os.environ.get("LIVEKIT_URL"),
        get_livekit_config().get("http_url"),
        get_livekit_config().get("ws_url"),
    ):
        text = str(candidate or "").strip()
        if not text:
            continue
        try:
            from urllib.parse import urlparse

            parsed = urlparse(text.replace("ws://", "http://").replace("wss://", "https://"))
            if parsed.hostname:
                return parsed.hostname
        except Exception:
            continue
    return "localhost"


def get_livekit_http_url() -> str:
    """Get LiveKit HTTP URL (servers.yaml livekit.host → config overlay → env → localhost)."""
    apply_servers_to_environ()
    url = str(get_livekit_config().get("http_url") or "").strip()
    if url:
        return url.rstrip("/")

    env_url = str(os.environ.get("LIVEKIT_HTTP_URL") or "").strip()
    if env_url:
        return env_url.rstrip("/")

    http_url, _ = _livekit_urls_from_servers()
    if http_url:
        return http_url

    # Fallback to WS URL conversion
    ws_url = get_livekit_ws_url()
    if ws_url.startswith("ws://"):
        return ws_url.replace("ws://", "http://", 1).rstrip("/")
    if ws_url.startswith("wss://"):
        return ws_url.replace("wss://", "https://", 1).rstrip("/")
    return f"http://{get_livekit_host()}:7880"


def get_livekit_ws_url() -> str:
    """Get LiveKit WebSocket URL (servers.yaml livekit.host → config overlay → env → localhost)."""
    apply_servers_to_environ()
    url = str(get_livekit_config().get("ws_url") or "").strip()
    if url:
        return url

    env_url = str(os.environ.get("LIVEKIT_URL") or "").strip()
    if env_url:
        return env_url

    _, ws_url = _livekit_urls_from_servers()
    if ws_url:
        return ws_url

    # Fallback to livekit-sip.yaml (legacy)
    sip_cfg = load_livekit_sip_config()
    if sip_cfg.get("ws_url"):
        raw = str(sip_cfg["ws_url"]).strip()
        if raw.startswith("http://"):
            return raw.replace("http://", "ws://", 1)
        if raw.startswith("https://"):
            return raw.replace("https://", "wss://", 1)
        return raw

    return f"ws://{get_livekit_host()}:7880"


def get_livekit_api_key() -> str:
    """Get LiveKit API key"""
    key = get_livekit_config().get("api_key")
    if key:
        return key
    
    # Fallback to livekit-sip.yaml
    sip_cfg = load_livekit_sip_config()
    if sip_cfg.get("api_key"):
        return str(sip_cfg["api_key"])
    
    return os.environ.get("LIVEKIT_API_KEY", "")


def get_livekit_api_secret() -> str:
    """Get LiveKit API secret"""
    secret = get_livekit_config().get("api_secret")
    if secret:
        return secret
    
    # Fallback to livekit-sip.yaml
    sip_cfg = load_livekit_sip_config()
    if sip_cfg.get("api_secret"):
        return str(sip_cfg["api_secret"])
    
    return os.environ.get("LIVEKIT_API_SECRET", "")


def get_sip_trunk_address() -> str:
    """Get SIP trunk address"""
    return get_sip_trunk_config().get("address", "192.168.1.35")


def get_sip_trunk_name() -> str:
    """Get SIP trunk name"""
    return get_sip_trunk_config().get("name", "asterisk-trunk")


def get_api_server_host() -> str:
    """Get API server host"""
    return get_api_server_config().get("host", "0.0.0.0")


def get_api_server_port() -> int:
    """Get API server port"""
    return get_api_server_config().get("port", 8001)


def get_webhook_logger_host() -> str:
    """Get webhook logger host"""
    return get_webhook_logger_config().get("host", "0.0.0.0")


def get_webhook_logger_port() -> int:
    """Get webhook logger port"""
    return get_webhook_logger_config().get("port", 9802)


def get_webhook_logger_logs_dir() -> str:
    """Get webhook logger logs directory"""
    return get_webhook_logger_config().get("logs_dir", "/var/www/html/livekit/logs/webhook")


def get_logs_config() -> Dict[str, Any]:
    """Get logs configuration"""
    config = get_config()
    return config.get("logs", {}) if isinstance(config, dict) else {}


def get_calls_logs_dir() -> str:
    """Get call logs directory"""
    return get_logs_config().get("calls_dir", "/var/www/html/livekit/logs/calls")


def get_sip_logs_dir() -> str:
    """Get SIP logs directory"""
    return get_logs_config().get("sip_dir", "/var/www/html/livekit/logs/sip")


def get_base_logs_dir() -> str:
    """Get base logs directory"""
    return get_logs_config().get("base_dir", "/var/www/html/livekit/logs")


def _safe_log_path_segment(value: Any, *, default: str = "unknown") -> str:
    text = str(value or "").strip()
    if not text:
        return default
    # Keep path segments filesystem-safe (no separators / traversal).
    text = text.replace("\\", "_").replace("/", "_").replace("..", "_")
    text = "".join(ch if (ch.isalnum() or ch in ("-", "_", ".", "+")) else "_" for ch in text)
    return text.strip("._") or default


def normalize_call_direction(raw: Any) -> str:
    """Map call_type / direction hints to incoming|outgoing."""
    text = str(raw or "").strip().lower()
    if text in {"in", "inbound", "incoming", "ivr_in"}:
        return "incoming"
    if text in {"out", "outbound", "outgoing", "dialer"}:
        return "outgoing"
    return "incoming" if not text else (
        "outgoing" if "out" in text else "incoming" if "in" in text else "incoming"
    )


DEFAULT_CALL_LOG_PATH_TEMPLATE = "{tenant_id}/{direction}/{did}/{year}/{month}/{day}/{phone}"


def get_default_log_path_template() -> str:
    logs = get_logs_config()
    raw = logs.get("path_template") if isinstance(logs, dict) else None
    return str(raw or DEFAULT_CALL_LOG_PATH_TEMPLATE).strip()


def get_named_logs_config(name: str, default_root: str) -> Dict[str, Any]:
    """Read logs.<name> {root, path_template} with shared defaults."""
    logs = get_logs_config() if isinstance(get_logs_config(), dict) else {}
    block = logs.get(name) if isinstance(logs.get(name), dict) else {}
    root = (block or {}).get("root") or default_root
    template = (
        (block or {}).get("path_template")
        or logs.get("path_template")
        or DEFAULT_CALL_LOG_PATH_TEMPLATE
    )
    return {"root": str(root).rstrip("/"), "path_template": str(template).strip()}


def build_named_log_dir(
    name: str,
    default_root: str,
    *,
    tenant_id: Optional[Any] = None,
    direction: Optional[Any] = None,
    did: Optional[Any] = None,
    phone: Optional[Any] = None,
    when: Optional[Any] = None,
) -> str:
    cfg = get_named_logs_config(name, default_root)
    return build_scoped_log_dir(
        root=cfg["root"],
        path_template=cfg["path_template"],
        tenant_id=tenant_id,
        direction=direction,
        did=did,
        phone=phone,
        when=when,
    )


def build_calls_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir("calls", str(_PROJECT_ROOT / "logs" / "calls"), **kwargs)


def build_sip_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir("sip", str(_PROJECT_ROOT / "logs" / "sip"), **kwargs)


def build_bridge_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir(
        "bridge", str(_PROJECT_ROOT / "logs" / "convox_bridge"), **kwargs
    )


def build_recordings_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir(
        "recordings", str(_PROJECT_ROOT / "recordings"), **kwargs
    )


def build_incoming_recordings_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir(
        "incoming_recordings",
        str(_PROJECT_ROOT / "Incoming" / "recordings"),
        **kwargs,
    )


def build_vendor_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir(
        "vendor", str(_PROJECT_ROOT / "logs" / "vendor"), **kwargs
    )


def _vendor_logs_config() -> Dict[str, Any]:
    try:
        cfg = get_config()
    except Exception:
        return {}
    logs = cfg.get("logs") if isinstance(cfg, dict) else None
    vendor = logs.get("vendor") if isinstance(logs, dict) else None
    return vendor if isinstance(vendor, dict) else {}


def _config_truthy(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def is_vendor_call_log_enabled() -> bool:
    """
    Whether to mirror journal lines into logs/vendor/... per-call files.

    Source of truth: config/config.yaml → logs.vendor.enabled
    Fallback: env VENDOR_CALL_LOG_ENABLED (only if yaml key is absent).
    """
    vendor = _vendor_logs_config()
    if "enabled" in vendor:
        return _config_truthy(vendor.get("enabled"), default=False)
    env = os.environ.get("VENDOR_CALL_LOG_ENABLED")
    if env is not None and str(env).strip() != "":
        return _config_truthy(env, default=False)
    return False


def get_vendor_call_logs_root() -> str:
    """Root directory for vendor per-call logs (config/config.yaml → logs.vendor.root)."""
    vendor = _vendor_logs_config()
    root = str(vendor.get("root") or "").strip()
    if root:
        return root
    return str(_PROJECT_ROOT / "logs" / "vendor")


def apply_vendor_call_log_from_config() -> bool:
    """Force VENDOR_CALL_LOG_ENABLED from config.yaml (overrides .env.local)."""
    vendor = _vendor_logs_config()
    if "enabled" in vendor:
        enabled = _config_truthy(vendor.get("enabled"), default=False)
    else:
        enabled = is_vendor_call_log_enabled()
    os.environ["VENDOR_CALL_LOG_ENABLED"] = "1" if enabled else "0"
    try:
        os.environ["VENDOR_CALL_LOGS_ROOT"] = get_vendor_call_logs_root()
    except Exception:
        pass
    return enabled


def build_sip_media_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir(
        "sip_media", str(_PROJECT_ROOT / "logs" / "sip_media"), **kwargs
    )


def build_disconnect_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir(
        "disconnect", str(_PROJECT_ROOT / "logs" / "disconnect"), **kwargs
    )


def build_website_api_log_dir(**kwargs: Any) -> str:
    return build_named_log_dir(
        "website_api",
        str(_PROJECT_ROOT / "logs" / "website-api"),
        **kwargs,
    )


def get_voicebot_logs_config() -> Dict[str, Any]:
    cfg = get_named_logs_config("voicebot", str(_PROJECT_ROOT / "voicebot_logs"))
    root_text = cfg["root"]
    if root_text.endswith("/inbound") or root_text.endswith("/outgoing") or root_text.endswith("/incoming"):
        root_text = str(Path(root_text).parent)
    env_root = (os.environ.get("VOICEBOT_LOGS_ROOT") or "").strip()
    if env_root:
        root_text = env_root.rstrip("/")
        if root_text.endswith("/inbound") or root_text.endswith("/outgoing") or root_text.endswith("/incoming"):
            root_text = str(Path(root_text).parent)
    template = (
        os.environ.get("VOICEBOT_LOGS_PATH_TEMPLATE")
        or cfg["path_template"]
        or get_default_log_path_template()
    )
    return {"root": root_text, "path_template": str(template).strip()}


def get_transcripts_logs_config() -> Dict[str, Any]:
    cfg = get_named_logs_config(
        "transcripts", str(_PROJECT_ROOT / "Incoming" / "transcripts")
    )
    root = (os.environ.get("TRANSCRIPTS_DIR") or cfg["root"]).rstrip("/")
    template = (
        os.environ.get("TRANSCRIPTS_PATH_TEMPLATE")
        or cfg["path_template"]
        or "{tenant_id}/{direction}/{did}/{year}/{month}/{day}"
    )
    return {"root": root, "path_template": str(template).strip()}


def get_transcriptions_logs_config() -> Dict[str, Any]:
    cfg = get_named_logs_config(
        "transcriptions", "/var/www/html/voicebot_transcriptions"
    )
    root = (os.environ.get("VOICEBOT_TRANSCRIPTIONS_ROOT") or cfg["root"]).rstrip("/")
    template = (
        os.environ.get("VOICEBOT_TRANSCRIPTIONS_PATH_TEMPLATE")
        or cfg["path_template"]
        or get_default_log_path_template()
    )
    return {"root": root, "path_template": str(template).strip()}


def build_scoped_log_dir(
    *,
    root: str,
    path_template: str,
    tenant_id: Optional[Any] = None,
    direction: Optional[Any] = None,
    did: Optional[Any] = None,
    phone: Optional[Any] = None,
    when: Optional[Any] = None,
) -> str:
    """
    Build tenant/direction/did scoped log directory.

    Default template:
      {tenant_id}/{direction}/{did}/{year}/{month}/{day}/{phone}
    """
    from datetime import datetime as _dt

    started = when if isinstance(when, _dt) else _dt.now()
    values = {
        "tenant_id": _safe_log_path_segment(tenant_id, default="unknown"),
        "direction": normalize_call_direction(direction),
        "did": _safe_log_path_segment(did, default="unknown"),
        "phone": _safe_log_path_segment(phone, default="unknown"),
        "year": f"{started.year:04d}",
        "month": f"{started.month:02d}",
        "day": f"{started.day:02d}",
        "date": started.strftime("%Y-%m-%d"),
    }
    template = (path_template or "").strip().strip("/")
    try:
        relative = template.format(**values) if template else ""
    except Exception:
        relative = (
            f"{values['tenant_id']}/{values['direction']}/{values['did']}/"
            f"{values['year']}/{values['month']}/{values['day']}/{values['phone']}"
        )
    relative = "/".join(part for part in relative.split("/") if part and part != ".")
    return str(Path(str(root).rstrip("/")) / relative) if relative else str(root).rstrip("/")


def build_voicebot_call_log_dir(
    *,
    tenant_id: Optional[Any] = None,
    direction: Optional[Any] = None,
    did: Optional[Any] = None,
    phone: Optional[Any] = None,
    when: Optional[Any] = None,
) -> str:
    cfg = get_voicebot_logs_config()
    return build_scoped_log_dir(
        root=cfg["root"],
        path_template=cfg["path_template"],
        tenant_id=tenant_id,
        direction=direction,
        did=did,
        phone=phone,
        when=when,
    )


def build_transcript_log_dir(
    *,
    tenant_id: Optional[Any] = None,
    direction: Optional[Any] = None,
    did: Optional[Any] = None,
    phone: Optional[Any] = None,
    when: Optional[Any] = None,
) -> str:
    cfg = get_transcripts_logs_config()
    return build_scoped_log_dir(
        root=cfg["root"],
        path_template=cfg["path_template"],
        tenant_id=tenant_id,
        direction=direction,
        did=did,
        phone=phone,
        when=when,
    )


def build_transcription_json_log_dir(
    *,
    tenant_id: Optional[Any] = None,
    direction: Optional[Any] = None,
    did: Optional[Any] = None,
    phone: Optional[Any] = None,
    when: Optional[Any] = None,
) -> str:
    cfg = get_transcriptions_logs_config()
    return build_scoped_log_dir(
        root=cfg["root"],
        path_template=cfg["path_template"],
        tenant_id=tenant_id,
        direction=direction,
        did=did,
        phone=phone,
        when=when,
    )


def get_database_config() -> Dict[str, Any]:
    """Get database configuration (hosts from config/servers.yaml when present)."""
    apply_servers_to_environ()
    config = get_config()
    db = dict(config.get("database", {}) or {})
    # Env wins over yaml.
    if os.environ.get("CALL_DB_HOST"):
        db["host"] = os.environ["CALL_DB_HOST"]
    if os.environ.get("CALL_DB_PORT"):
        try:
            db["port"] = int(os.environ["CALL_DB_PORT"])
        except ValueError:
            pass
    if os.environ.get("CALL_DB_USER"):
        db["user"] = os.environ["CALL_DB_USER"]
    if os.environ.get("CALL_DB_PASSWORD"):
        db["password"] = os.environ["CALL_DB_PASSWORD"]
    if os.environ.get("CALL_DB_NAME"):
        db["database"] = os.environ["CALL_DB_NAME"]
    return db


def _as_config_bool(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "y", "on"}


def get_mongo_config() -> Dict[str, Any]:
    """
    MongoDB settings for optional historical call_details mirroring.
    Priority: env → servers.yaml → config.yaml → defaults.
    """
    apply_servers_to_environ()
    mongo = _server_block("mongodb")
    default_uri = ""
    if mongo.get("uri"):
        default_uri = str(mongo["uri"]).strip()
    elif mongo.get("host"):
        default_uri = f"mongodb://{mongo['host']}:{int(mongo.get('port') or 27017)}"
    if not default_uri:
        default_uri = f"mongodb://{get_mongodb_host()}:27017"

    base: Dict[str, Any] = {
        "uri": default_uri,
        "database": str(mongo.get("database") or "call_management_historical"),
        "collection_prefix": str(mongo.get("collection_prefix") or "convoxccs_call_details"),
        "host": str(mongo.get("host") or get_mongodb_host()),
        "port": int(mongo.get("port") or 27017),
    }
    try:
        config = get_config()
        block = config.get("mongodb", {}) if isinstance(config, dict) else {}
        if isinstance(block, dict):
            if block.get("uri"):
                base["uri"] = str(block["uri"]).strip()
            if block.get("database"):
                base["database"] = str(block["database"]).strip()
            if block.get("collection_prefix"):
                base["collection_prefix"] = str(block["collection_prefix"]).strip()
    except Exception:
        pass

    if os.environ.get("MONGO_URI"):
        base["uri"] = os.environ["MONGO_URI"].strip()
    if os.environ.get("MONGO_DB_NAME"):
        base["database"] = os.environ["MONGO_DB_NAME"].strip()
    if os.environ.get("MONGO_COLLECTION_PREFIX"):
        base["collection_prefix"] = os.environ["MONGO_COLLECTION_PREFIX"].strip()
    return base


def is_mongo_db_insertion_enabled() -> bool:
    """
    Whether historical call details should also be written to MongoDB.
    Priority:
      1) env MONGO_DB_INSERTION / mongo_db_insertion
      2) config.yaml top-level mongo_db_insertion
      3) config.yaml mongodb.mongo_db_insertion / mongodb.enabled
    When false, only MySQL (normal path) is used.
    """
    for key in ("MONGO_DB_INSERTION", "mongo_db_insertion"):
        raw = os.environ.get(key)
        if raw is not None and str(raw).strip() != "":
            return _as_config_bool(raw, False)

    try:
        config = get_config()
        if not isinstance(config, dict):
            return False
        if "mongo_db_insertion" in config:
            return _as_config_bool(config.get("mongo_db_insertion"), False)
        mongo = config.get("mongodb")
        if isinstance(mongo, dict):
            if "mongo_db_insertion" in mongo:
                return _as_config_bool(mongo.get("mongo_db_insertion"), False)
            if "enabled" in mongo:
                return _as_config_bool(mongo.get("enabled"), False)
    except Exception:
        pass
    return False


def get_sip_database_config() -> Dict[str, Any]:
    """
    Optional: Separate DB for SIP Integration module.

    Hosts come from config/servers.yaml sip_mysql (overlaid into config.yaml).
    If not configured, callers should fall back to get_database_config().
    """
    apply_servers_to_environ()
    config = get_config()
    sip_db = dict(config.get("sip_database", {}) or {}) if isinstance(config, dict) else {}
    if not isinstance(sip_db, dict):
        sip_db = {}
    if os.environ.get("SIP_DB_HOST"):
        sip_db["host"] = os.environ["SIP_DB_HOST"]
    if os.environ.get("SIP_DB_PORT"):
        try:
            sip_db["port"] = int(os.environ["SIP_DB_PORT"])
        except ValueError:
            pass
    if os.environ.get("SIP_DB_USER"):
        sip_db["user"] = os.environ["SIP_DB_USER"]
    if os.environ.get("SIP_DB_PASSWORD"):
        sip_db["password"] = os.environ["SIP_DB_PASSWORD"]
    if os.environ.get("SIP_DB_NAME"):
        sip_db["database"] = os.environ["SIP_DB_NAME"]
    return sip_db


def get_transcript_logs_dir() -> str:
    """Get transcript logs directory"""
    return get_logs_config().get("transcript_dir", "/var/www/html/livekit/logs/transcript")


def load_root_config_json() -> Dict[str, Any]:
    """Load configuration from root config.json (fallback for provider keys)."""
    global _root_config_json
    if _root_config_json is not None:
        return _root_config_json
    
    config_path = _PROJECT_ROOT / "config.json"
    if not config_path.exists():
        _root_config_json = {}
        return _root_config_json
    
    try:
        import json
        with open(config_path, "r", encoding="utf-8") as f:
            _root_config_json = json.load(f) or {}
        return _root_config_json
    except Exception as e:
        logger.warning(f"Failed to load config.json from {config_path}: {e}")
        _root_config_json = {}
        return _root_config_json


def get_provider_config(provider_name: str) -> Dict[str, Any]:
    """Get configuration for a specific provider (Google, Azure, Groq, etc.)."""
    root_cfg = load_root_config_json()
    return root_cfg.get(provider_name, {})


def get_redis_config() -> Dict[str, Any]:
    """Get Redis configuration (host/port from config/servers.yaml when present)."""
    apply_servers_to_environ()
    redis = _server_block("redis")
    host = os.environ.get("REDIS_HOST") or redis.get("host") or "localhost"
    try:
        port = int(os.environ.get("REDIS_PORT") or redis.get("port") or 6379)
    except (TypeError, ValueError):
        port = 6379
    from_servers = {
        "address": os.environ.get("REDIS_ADDRESS") or f"{host}:{port}",
        "host": host,
        "port": port,
        "db": int(os.environ.get("REDIS_DB") or redis.get("db") or 0),
    }
    if os.environ.get("REDIS_PASSWORD") or redis.get("password"):
        from_servers["password"] = os.environ.get("REDIS_PASSWORD") or redis.get("password")
    if os.environ.get("REDIS_USERNAME") or redis.get("username"):
        from_servers["username"] = os.environ.get("REDIS_USERNAME") or redis.get("username")

    # Prefer servers.yaml / env; fall back to livekit-sip.yaml / config.yaml.
    sip_cfg = load_livekit_sip_config()
    if isinstance(sip_cfg.get("redis"), dict) and not redis:
        return sip_cfg["redis"]

    config = get_config()
    cfg = config.get("redis") if isinstance(config, dict) else None
    if isinstance(cfg, dict):
        merged = dict(cfg)
        merged.update({k: v for k, v in from_servers.items() if v is not None})
        return merged
    return from_servers
