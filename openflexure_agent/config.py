"""Configuration management for OpenFlexure Agent."""

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()

_last_env_mtime: Optional[float] = Path(".env").stat().st_mtime if Path(".env").exists() else None


SUPPORTED_GEMINI_MODELS = ("gemini-4-hydrogen", "gemini-3.8-flash")
VERTEX_GEMINI_4_LOCATIONS = ("global", "us", "eu")


def normalize_gemini_model(model: Optional[str]) -> str:
    """Ensure model identifier is one of the supported models (migrating removed defaults)."""
    if not model or model == "gemini-2.5-flash":
        return "gemini-4-hydrogen"
    return model


def resolve_vertex_location(model: str, location: Optional[str]) -> str:
    """Resolve the correct Vertex AI endpoint location for the target Gemini model.

    Gemini 4 Hydrogen ('gemini-4-hydrogen') is served on the global Vertex AI
    endpoint (https://aiplatform.googleapis.com/, location='global') and the 'us'/'eu'
    multi-regions rather than single regional endpoints such as 'us-central1'.
    """
    loc = (location or "").strip() or "global"
    if model.startswith("gemini-4") and loc not in VERTEX_GEMINI_4_LOCATIONS:
        return "global"
    return loc


def _sanitize_env_value(value: Optional[str]) -> str:
    """Strip CR, LF, and NUL characters to prevent .env newline/variable injection."""
    if value is None:
        return ""
    return re.sub(r"[\r\n\x00]+", "", str(value)).strip()


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # OpenFlexure microscope base URL (e.g. http://microscope.local:5000 or http://192.168.1.100:5000)
    base_url: str = Field(
        default="http://microscope.local:5000",
        alias="OPENFLEXURE_BASE_URL",
        description="Base URL of OpenFlexure microscope HTTP server",
    )

    # Standard HTTP request timeout in seconds
    timeout_seconds: float = Field(
        default=10.0,
        alias="OPENFLEXURE_TIMEOUT_SECONDS",
        description="Timeout for direct HTTP calls in seconds",
    )

    # Action polling timeout in seconds (for moves, autofocus, captures, scans)
    action_timeout_seconds: float = Field(
        default=120.0,
        alias="OPENFLEXURE_ACTION_TIMEOUT_SECONDS",
        description="Timeout for asynchronous OpenFlexure actions in seconds",
    )

    # Polling interval in seconds
    action_poll_interval_seconds: float = Field(
        default=0.25,
        alias="OPENFLEXURE_ACTION_POLL_INTERVAL_SECONDS",
        description="Polling frequency for pending actions",
    )

    # Enable mock mode
    mock_mode: bool = Field(
        default=False,
        alias="OPENFLEXURE_MOCK_MODE",
        description="Enable simulated microscope backend without hardware",
    )

    # --- Google AI Studio Configuration ---
    google_api_key: Optional[str] = Field(
        default=None,
        alias="GOOGLE_API_KEY",
        description="Google AI Studio API key for Gemini LLM agent",
    )

    # --- Google Cloud Vertex AI Configuration ---
    google_genai_use_vertexai: bool = Field(
        default=False,
        alias="GOOGLE_GENAI_USE_VERTEXAI",
        description="Enable Vertex AI mode for Gemini requests (true/false)",
    )

    google_cloud_project: Optional[str] = Field(
        default=None,
        alias="GOOGLE_CLOUD_PROJECT",
        description="Google Cloud Project ID for Vertex AI",
    )

    google_cloud_location: Optional[str] = Field(
        default="global",
        alias="GOOGLE_CLOUD_LOCATION",
        description="Google Cloud location for Vertex AI (e.g. global, us, eu)",
    )

    google_application_credentials: Optional[str] = Field(
        default=None,
        alias="GOOGLE_APPLICATION_CREDENTIALS",
        description="Path to Google Cloud Service Account JSON key file",
    )

    # --- Local LLM / LM Studio Configuration ---
    local_llm_base_url: str = Field(
        default="http://127.0.0.1:1234",
        alias="LOCAL_LLM_BASE_URL",
        description="Base URL of local LM Studio or OpenAI-compatible LLM server",
    )

    local_llm_model: Optional[str] = Field(
        default=None,
        alias="LOCAL_LLM_MODEL",
        description="Detected or configured model ID served by the local LLM endpoint",
    )

    # --- Model Selection ---
    default_gemini_model: str = Field(
        default="gemini-4-hydrogen",
        alias="DEFAULT_GEMINI_MODEL",
        description="Default LLM model (e.g. gemini-4-hydrogen, gemini-3.8-flash, or local/<model_id>)",
    )

    # --- Image Capture Storage ---
    default_capture_dir: str = Field(
        default="captures",
        alias="OPENFLEXURE_DEFAULT_CAPTURE_DIR",
        description="Default local directory where captured images are downloaded and saved",
    )

    save_on_microscope: bool = Field(
        default=False,
        alias="OPENFLEXURE_SAVE_ON_MICROSCOPE",
        description="Whether to also retain captured images on the local microscope hardware storage (SD card)",
    )

    # --- Object Segmentation (SAM 3) ---
    segmentation_model_id: str = Field(
        default="facebook/sam3",
        alias="SEGMENTATION_MODEL_ID",
        description="Hugging Face model ID for promptable object segmentation (default: facebook/sam3)",
    )

    segmentation_device: str = Field(
        default="auto",
        alias="SEGMENTATION_DEVICE",
        description="Device for segmentation inference ('auto', 'cuda', or 'cpu')",
    )

    segmentation_threshold: float = Field(
        default=0.25,
        alias="SEGMENTATION_THRESHOLD",
        description="Detection confidence score threshold for segmentation instances",
    )

    segmentation_mask_threshold: float = Field(
        default=0.5,
        alias="SEGMENTATION_MASK_THRESHOLD",
        description="Binary mask probability threshold for segmentation masks",
    )

    hf_token: Optional[str] = Field(
        default=None,
        alias="HF_TOKEN",
        description="Hugging Face access token for gated segmentation models such as facebook/sam3",
    )

    @field_validator(
        "base_url",
        "google_api_key",
        "google_cloud_project",
        "google_cloud_location",
        "google_application_credentials",
        "local_llm_base_url",
        "local_llm_model",
        "default_gemini_model",
        "default_capture_dir",
        "segmentation_model_id",
        "segmentation_device",
        "hf_token",
        mode="before",
    )
    @classmethod
    def _strip_control_newlines(cls, v):
        if isinstance(v, str):
            cleaned = _sanitize_env_value(v)
            return cleaned
        return v

    def save_to_env_file(self, filepath: str = ".env") -> None:
        """Write current settings to a formatted .env file (mode 0600) and update os.environ."""
        lines = [
            "# OpenFlexure Microscope Agent Configuration",
            "# Generated via Web UI setup",
            "",
            "# --- OpenFlexure Microscope Hardware Connection ---",
            f"OPENFLEXURE_BASE_URL={_sanitize_env_value(self.base_url)}",
            f"OPENFLEXURE_TIMEOUT_SECONDS={self.timeout_seconds}",
            f"OPENFLEXURE_ACTION_TIMEOUT_SECONDS={self.action_timeout_seconds}",
            f"OPENFLEXURE_ACTION_POLL_INTERVAL_SECONDS={self.action_poll_interval_seconds}",
            f"OPENFLEXURE_MOCK_MODE={'true' if self.mock_mode else 'false'}",
            "",
            "# --- Image Capture Storage ---",
            f"OPENFLEXURE_DEFAULT_CAPTURE_DIR={_sanitize_env_value(self.default_capture_dir) or 'captures'}",
            f"OPENFLEXURE_SAVE_ON_MICROSCOPE={'true' if self.save_on_microscope else 'false'}",
            "",
            "# --- Google AI Studio (Gemini Developer API) ---",
            f"GOOGLE_API_KEY={_sanitize_env_value(self.google_api_key)}",
            "",
            "# --- Google Cloud Vertex AI ---",
            f"GOOGLE_GENAI_USE_VERTEXAI={'true' if self.google_genai_use_vertexai else 'false'}",
            f"GOOGLE_CLOUD_PROJECT={_sanitize_env_value(self.google_cloud_project)}",
            f"GOOGLE_CLOUD_LOCATION={_sanitize_env_value(self.google_cloud_location) or 'global'}",
            f"GOOGLE_APPLICATION_CREDENTIALS={_sanitize_env_value(self.google_application_credentials)}",
            "",
            "# --- Local LLM / LM Studio Endpoint ---",
            f"LOCAL_LLM_BASE_URL={_sanitize_env_value(self.local_llm_base_url) or 'http://127.0.0.1:1234'}",
            f"LOCAL_LLM_MODEL={_sanitize_env_value(self.local_llm_model)}",
            "",
            "# --- Default Model ---",
            f"DEFAULT_GEMINI_MODEL={_sanitize_env_value(self.default_gemini_model) or 'gemini-4-hydrogen'}",
            "",
            "# --- Object Segmentation (SAM 3) ---",
            f"SEGMENTATION_MODEL_ID={_sanitize_env_value(self.segmentation_model_id) or 'facebook/sam3'}",
            f"SEGMENTATION_DEVICE={_sanitize_env_value(self.segmentation_device) or 'auto'}",
            f"SEGMENTATION_THRESHOLD={self.segmentation_threshold}",
            f"SEGMENTATION_MASK_THRESHOLD={self.segmentation_mask_threshold}",
            f"HF_TOKEN={_sanitize_env_value(self.hf_token)}",
            "",
        ]

        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        try:
            os.chmod(filepath, 0o600)
        except OSError:
            pass

        # Apply to current process os.environ
        os.environ["OPENFLEXURE_BASE_URL"] = self.base_url
        os.environ["OPENFLEXURE_MOCK_MODE"] = "true" if self.mock_mode else "false"
        os.environ["OPENFLEXURE_DEFAULT_CAPTURE_DIR"] = self.default_capture_dir
        os.environ["OPENFLEXURE_SAVE_ON_MICROSCOPE"] = "true" if self.save_on_microscope else "false"
        if self.google_api_key:
            os.environ["GOOGLE_API_KEY"] = self.google_api_key
            os.environ["GEMINI_API_KEY"] = self.google_api_key
        else:
            if "GOOGLE_API_KEY" in os.environ:
                del os.environ["GOOGLE_API_KEY"]
            if "GEMINI_API_KEY" in os.environ:
                del os.environ["GEMINI_API_KEY"]

        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "true" if self.google_genai_use_vertexai else "false"
        if self.google_cloud_project:
            os.environ["GOOGLE_CLOUD_PROJECT"] = self.google_cloud_project
        if self.google_cloud_location:
            os.environ["GOOGLE_CLOUD_LOCATION"] = self.google_cloud_location
        if self.google_application_credentials:
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = self.google_application_credentials
        os.environ["LOCAL_LLM_BASE_URL"] = self.local_llm_base_url
        if self.local_llm_model:
            os.environ["LOCAL_LLM_MODEL"] = self.local_llm_model
        elif "LOCAL_LLM_MODEL" in os.environ:
            del os.environ["LOCAL_LLM_MODEL"]
        os.environ["DEFAULT_GEMINI_MODEL"] = self.default_gemini_model
        os.environ["SEGMENTATION_MODEL_ID"] = self.segmentation_model_id
        os.environ["SEGMENTATION_DEVICE"] = self.segmentation_device
        os.environ["SEGMENTATION_THRESHOLD"] = str(self.segmentation_threshold)
        os.environ["SEGMENTATION_MASK_THRESHOLD"] = str(self.segmentation_mask_threshold)
        if self.hf_token:
            os.environ["HF_TOKEN"] = self.hf_token
        elif "HF_TOKEN" in os.environ:
            del os.environ["HF_TOKEN"]

        # Invalidate cache and update tracked .env mtime
        global _last_env_mtime
        env_p = Path(filepath)
        _last_env_mtime = env_p.stat().st_mtime if env_p.exists() else None
        _get_cached_settings.cache_clear()


@lru_cache
def _get_cached_settings() -> Settings:
    """Internal cached settings loader."""
    settings = Settings()
    os.environ["OPENFLEXURE_DEFAULT_CAPTURE_DIR"] = settings.default_capture_dir
    os.environ["OPENFLEXURE_SAVE_ON_MICROSCOPE"] = "true" if settings.save_on_microscope else "false"
    if settings.google_api_key:
        os.environ["GOOGLE_API_KEY"] = settings.google_api_key
        os.environ["GEMINI_API_KEY"] = settings.google_api_key
    if settings.google_genai_use_vertexai:
        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "true"
        if settings.google_cloud_project:
            os.environ["GOOGLE_CLOUD_PROJECT"] = settings.google_cloud_project
        if settings.google_cloud_location:
            os.environ["GOOGLE_CLOUD_LOCATION"] = settings.google_cloud_location
    if settings.hf_token:
        os.environ["HF_TOKEN"] = settings.hf_token
    return settings


def get_settings() -> Settings:
    """Return application settings, automatically reloading if .env changed on disk."""
    global _last_env_mtime
    env_path = Path(".env")
    current_mtime = env_path.stat().st_mtime if env_path.exists() else None
    if current_mtime != _last_env_mtime:
        _last_env_mtime = current_mtime
        if current_mtime is not None:
            load_dotenv(dotenv_path=env_path, override=True)
        _get_cached_settings.cache_clear()
    return _get_cached_settings()


get_settings.cache_clear = _get_cached_settings.cache_clear  # type: ignore[attr-defined]
