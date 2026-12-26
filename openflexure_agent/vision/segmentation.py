"""Promptable object segmentation engine using Meta SAM 3 (facebook/sam3)."""

from __future__ import annotations

import asyncio
import base64
import re
import threading
import time
import uuid
from collections import OrderedDict
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from openflexure_agent.capture_catalog import (
    normalize_tags,
    record_capture_metadata,
    resolve_safe_capture_file,
    safe_capture_dest_path,
)
from openflexure_agent.config import Settings, get_settings

HighlightMode = Literal["overlay", "contours", "masks"]

_MAX_PREVIEW_ITEMS = 20
_PREVIEW_STORE: OrderedDict[str, Dict[str, Any]] = OrderedDict()
_PREVIEW_LOCK = threading.Lock()

# High-contrast, colorblind-friendly RGB palette for instance overlays
_INSTANCE_PALETTE: List[Tuple[int, int, int]] = [
    (20, 184, 166),   # Teal
    (245, 158, 11),   # Amber
    (236, 72, 153),   # Pink
    (59, 130, 246),   # Blue
    (168, 85, 247),   # Purple
    (34, 197, 94),    # Green
    (239, 68, 68),    # Red
    (6, 182, 212),    # Cyan
    (234, 179, 8),    # Yellow
    (249, 115, 22),   # Orange
]


class SegmentationInstance(BaseModel):
    """Single detected and segmented object instance."""

    id: int
    score: float
    bbox_xyxy: List[float] = Field(description="[x1, y1, x2, y2] in pixel coordinates")
    area_px: int
    centroid_xy: List[float] = Field(description="[cx, cy] in pixel coordinates")


class SegmentationResult(BaseModel):
    """Structured result of running promptable segmentation on a microscope image (held in memory until saved)."""

    preview_id: str
    prompt: str
    model_id: str
    device: str
    highlight_mode: str
    image_width: int
    image_height: int
    count: int
    instances: List[SegmentationInstance] = Field(default_factory=list)
    suggested_filename: str
    tags: List[str] = Field(default_factory=list)


def _store_preview(jpeg_bytes: bytes, meta: Dict[str, Any]) -> str:
    """Store rendered segmentation JPEG bytes in a bounded in-memory preview cache."""
    preview_id = f"seg_{uuid.uuid4().hex[:12]}"
    with _PREVIEW_LOCK:
        _PREVIEW_STORE[preview_id] = {"bytes": jpeg_bytes, "meta": meta}
        while len(_PREVIEW_STORE) > _MAX_PREVIEW_ITEMS:
            _PREVIEW_STORE.popitem(last=False)
    return preview_id


def get_preview_bytes(preview_id: str) -> Optional[bytes]:
    """Retrieve in-memory JPEG bytes for a segmentation preview ID."""
    with _PREVIEW_LOCK:
        entry = _PREVIEW_STORE.get(preview_id)
        return entry["bytes"] if entry else None


def save_preview_to_captures(
    preview_id: str,
    save_dir: Path,
    filename: Optional[str] = None,
) -> Dict[str, Any]:
    """Persist an in-memory segmentation preview into `save_dir` with the 'segmentation' tag."""
    with _PREVIEW_LOCK:
        entry = _PREVIEW_STORE.get(preview_id)
        if not entry:
            raise FileNotFoundError(
                f"Segmentation preview '{preview_id}' was not found or has expired. Please run segmentation again."
            )
        jpeg_bytes: bytes = entry["bytes"]
        meta: Dict[str, Any] = dict(entry["meta"])

    resolved_base = save_dir.expanduser().resolve()
    resolved_base.mkdir(parents=True, exist_ok=True)
    suggested = meta.get("suggested_filename") or f"{preview_id}.jpeg"
    _, out_name, out_path = safe_capture_dest_path(
        resolved_base,
        filename or suggested,
        default_stem=Path(suggested).stem or preview_id,
    )
    out_path.write_bytes(jpeg_bytes)

    tags = normalize_tags(["segmentation", meta.get("prompt", "")])
    record_capture_metadata(
        resolved_base,
        out_path,
        tags=tags,
        annotations={
            "segmentation_prompt": meta.get("prompt"),
            "segmentation_model": meta.get("model_id"),
            "object_count": meta.get("count"),
            "highlight_mode": meta.get("highlight_mode"),
        },
    )
    gallery_path = out_path.resolve().relative_to(resolved_base).as_posix()
    return {
        "status": "success",
        "preview_id": preview_id,
        "filename": out_name,
        "local_path": str(out_path.resolve()),
        "gallery_path": gallery_path,
        "tags": tags,
        "saved_locally": True,
    }


def _import_vision_deps():
    """Import optional vision dependencies with a clear installation hint if missing."""
    try:
        import numpy as np
        import torch
        from PIL import Image, ImageDraw, ImageFont
        from transformers import Sam3Model, Sam3Processor

        return np, torch, Image, ImageDraw, ImageFont, Sam3Model, Sam3Processor
    except ImportError as exc:
        raise RuntimeError(
            "Object segmentation requires the optional [vision] dependencies "
            "(torch, torchvision, transformers, accelerate, pillow, numpy). "
            "Install them with: pip install -e \".[vision]\""
        ) from exc


def _resolve_device(requested_device: str, torch_module: Any) -> str:
    """Resolve 'auto', 'cuda', or 'cpu' into a concrete PyTorch device string."""
    req = (requested_device or "auto").strip().lower()
    if req == "auto":
        return "cuda" if torch_module.cuda.is_available() else "cpu"
    if req.startswith("cuda") and not torch_module.cuda.is_available():
        return "cpu"
    return req


def _sanitize_prompt_slug(prompt: str) -> str:
    """Convert a text prompt into a short filesystem-safe slug."""
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (prompt or "object").strip().lower()).strip("_")
    return slug[:40] or "object"


def _compute_mask_contour(mask_bool: Any, np_module: Any) -> Any:
    """Compute a 2-pixel-thick morphological boundary of a boolean 2D mask using NumPy."""
    if not mask_bool.any():
        return mask_bool
    padded = np_module.pad(mask_bool, pad_width=1, mode="constant", constant_values=False)
    eroded = (
        padded[1:-1, 1:-1]
        & padded[:-2, 1:-1]
        & padded[2:, 1:-1]
        & padded[1:-1, :-2]
        & padded[1:-1, 2:]
    )
    boundary = mask_bool & (~eroded)
    bp = np_module.pad(boundary, pad_width=1, mode="constant", constant_values=False)
    thick = (
        bp[1:-1, 1:-1]
        | bp[:-2, 1:-1]
        | bp[2:, 1:-1]
        | bp[1:-1, :-2]
        | bp[1:-1, 2:]
    )
    return thick


class SegmentationEngine:
    """Lazy-loaded, thread-safe SAM 3 segmentation engine."""

    def __init__(self, settings: Optional[Settings] = None):
        self._settings = settings
        self._lock = threading.Lock()
        self._model: Any = None
        self._processor: Any = None
        self._loaded_model_id: Optional[str] = None
        self._loaded_device: Optional[str] = None

    def _active_settings(self) -> Settings:
        return self._settings or get_settings()

    def _ensure_loaded(self) -> Tuple[Any, Any, str, str]:
        """Load SAM 3 model and processor once, or reload if model_id/device changed."""
        cfg = self._active_settings()
        np, torch, _, _, _, Sam3Model, Sam3Processor = _import_vision_deps()
        target_model_id = cfg.segmentation_model_id or "facebook/sam3"
        target_device = _resolve_device(cfg.segmentation_device, torch)

        with self._lock:
            if (
                self._model is not None
                and self._processor is not None
                and self._loaded_model_id == target_model_id
                and self._loaded_device == target_device
            ):
                return self._model, self._processor, target_model_id, target_device

            token = cfg.hf_token or None
            load_kwargs: Dict[str, Any] = {}
            if token:
                load_kwargs["token"] = token

            processor = Sam3Processor.from_pretrained(target_model_id, **load_kwargs)
            model = Sam3Model.from_pretrained(target_model_id, **load_kwargs)
            model = model.to(target_device)
            model.eval()

            self._processor = processor
            self._model = model
            self._loaded_model_id = target_model_id
            self._loaded_device = target_device
            return self._model, self._processor, target_model_id, target_device

    def segment_bytes_sync(
        self,
        image_bytes: bytes,
        prompt: str,
        source_stem: str = "capture",
        threshold: Optional[float] = None,
        mask_threshold: Optional[float] = None,
        highlight_mode: HighlightMode = "overlay",
    ) -> SegmentationResult:
        """Run synchronous SAM 3 segmentation on raw image bytes and cache the annotated overlay in memory."""
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("Segmentation prompt must be a non-empty text description (e.g. 'blood cell').")

        np, torch, Image, ImageDraw, ImageFont, _, _ = _import_vision_deps()
        cfg = self._active_settings()
        eff_threshold = float(threshold if threshold is not None else cfg.segmentation_threshold)
        eff_mask_threshold = float(mask_threshold if mask_threshold is not None else cfg.segmentation_mask_threshold)
        if not (0.0 <= eff_threshold <= 1.0):
            raise ValueError(f"Segmentation threshold must be between 0.0 and 1.0 (got {eff_threshold}).")
        if not (0.0 <= eff_mask_threshold <= 1.0):
            raise ValueError(f"Mask threshold must be between 0.0 and 1.0 (got {eff_mask_threshold}).")
        eff_mode: HighlightMode = highlight_mode if highlight_mode in ("overlay", "contours", "masks") else "overlay"

        try:
            image = Image.open(BytesIO(image_bytes)).convert("RGB")
        except Exception as exc:
            raise ValueError("Invalid or unreadable image bytes provided for segmentation.") from exc
        width, height = image.size

        model, processor, model_id, device = self._ensure_loaded()
        post = self._run_single_pass(
            model=model,
            processor=processor,
            device=device,
            image=image,
            prompt=clean_prompt,
            threshold=eff_threshold,
            mask_threshold=eff_mask_threshold,
            torch_module=torch,
        )

        global_cands = self._extract_candidates(post, np_module=np)
        img_area = float(width * height)
        has_giant_cluster = any(c["area"] >= 0.20 * img_area for c in global_cands)
        needs_tiling = (len(global_cands) <= 3 and has_giant_cluster) or (len(global_cands) == 0)

        if needs_tiling and width >= 300 and height >= 300:
            all_cands = self._run_tiled_pass(
                model=model,
                processor=processor,
                device=device,
                image=image,
                prompt=clean_prompt,
                threshold=eff_threshold,
                mask_threshold=eff_mask_threshold,
                torch_module=torch,
                np_module=np,
            )
        else:
            # Filter out giant background/cluster masks if smaller instances exist
            filtered_global = [c for c in global_cands if c["area"] < 0.45 * img_area]
            all_cands = filtered_global if filtered_global else global_cands

        kept_cands = self._deduplicate_candidates(all_cands)
        annotated_img, instances = self._render_annotated_image(
            image=image,
            kept_cands=kept_cands,
            prompt=clean_prompt,
            highlight_mode=eff_mode,
            np_module=np,
            image_cls=Image,
            draw_cls=ImageDraw,
            font_cls=ImageFont,
        )

        buf = BytesIO()
        annotated_img.save(buf, format="JPEG", quality=92)
        jpeg_bytes = buf.getvalue()

        prompt_slug = _sanitize_prompt_slug(clean_prompt)
        suggested_filename = f"{source_stem}_seg_{prompt_slug}_{int(time.time())}.jpeg"
        tags = normalize_tags(["segmentation", clean_prompt])

        preview_id = _store_preview(
            jpeg_bytes,
            {
                "prompt": clean_prompt,
                "model_id": model_id,
                "count": len(instances),
                "highlight_mode": eff_mode,
                "suggested_filename": suggested_filename,
            },
        )

        return SegmentationResult(
            preview_id=preview_id,
            prompt=clean_prompt,
            model_id=model_id,
            device=device,
            highlight_mode=eff_mode,
            image_width=width,
            image_height=height,
            count=len(instances),
            instances=instances,
            suggested_filename=suggested_filename,
            tags=tags,
        )

    @staticmethod
    def _run_single_pass(
        model: Any,
        processor: Any,
        device: str,
        image: Any,
        prompt: str,
        threshold: float,
        mask_threshold: float,
        torch_module: Any,
    ) -> Dict[str, Any]:
        """Run a single SAM 3 forward pass and post-process instance masks."""
        width, height = image.size
        inputs = processor(images=image, text=prompt, return_tensors="pt")
        if hasattr(inputs, "to"):
            inputs = inputs.to(device)
        else:
            inputs = {k: (v.to(device) if hasattr(v, "to") else v) for k, v in inputs.items()}

        with torch_module.no_grad():
            outputs = model(**inputs)

        original_sizes = inputs.get("original_sizes")
        target_sizes = original_sizes.tolist() if hasattr(original_sizes, "tolist") else [[height, width]]
        return processor.post_process_instance_segmentation(
            outputs,
            threshold=threshold,
            mask_threshold=mask_threshold,
            target_sizes=target_sizes,
        )[0]

    @staticmethod
    def _extract_candidates(
        post_dict: Dict[str, Any],
        np_module: Any,
        offset_x: int = 0,
        offset_y: int = 0,
    ) -> List[Dict[str, Any]]:
        """Convert SAM 3 post-processed tensors into normalized candidate dicts."""
        raw_m = post_dict.get("masks", [])
        raw_b = post_dict.get("boxes", [])
        raw_s = post_dict.get("scores", [])
        m_np = raw_m.detach().cpu().numpy() if hasattr(raw_m, "detach") else np_module.asarray(raw_m)
        b_np = raw_b.detach().cpu().numpy() if hasattr(raw_b, "detach") else np_module.asarray(raw_b)
        s_np = raw_s.detach().cpu().numpy() if hasattr(raw_s, "detach") else np_module.asarray(raw_s)
        cands: List[Dict[str, Any]] = []
        n_p = len(m_np) if m_np is not None else 0
        for i in range(n_p):
            mb = np_module.asarray(m_np[i]) > 0.5
            area = int(mb.sum())
            if area < 16:
                continue
            sc = float(s_np[i]) if i < len(s_np) else 1.0
            if i < len(b_np):
                x1, y1, x2, y2 = [float(v) for v in b_np[i][:4]]
            else:
                ys_i, xs_i = np_module.where(mb)
                x1, y1, x2, y2 = float(xs_i.min()), float(ys_i.min()), float(xs_i.max()), float(ys_i.max())
            cands.append({
                "mask": mb,
                "box": [x1 + offset_x, y1 + offset_y, x2 + offset_x, y2 + offset_y],
                "score": sc,
                "area": area,
                "offset": (offset_x, offset_y),
            })
        return cands

    def _run_tiled_pass(
        self,
        model: Any,
        processor: Any,
        device: str,
        image: Any,
        prompt: str,
        threshold: float,
        mask_threshold: float,
        torch_module: Any,
        np_module: Any,
    ) -> List[Dict[str, Any]]:
        """Run 3x3 overlapping tiled inference for dense microscopy fields."""
        width, height = image.size
        grid_x, grid_y, overlap = 3, 3, 0.20
        step_x = width / (grid_x - (grid_x - 1) * overlap)
        step_y = height / (grid_y - (grid_y - 1) * overlap)
        tile_w, tile_h = int(round(step_x)), int(round(step_y))
        stride_x = int(round(step_x * (1.0 - overlap)))
        stride_y = int(round(step_y * (1.0 - overlap)))

        all_cands: List[Dict[str, Any]] = []
        for gy in range(grid_y):
            for gx in range(grid_x):
                x0 = min(max(0, gx * stride_x), max(0, width - tile_w))
                y0 = min(max(0, gy * stride_y), max(0, height - tile_h))
                tile_img = image.crop((x0, y0, min(width, x0 + tile_w), min(height, y0 + tile_h)))
                tw, th = tile_img.size
                t_post = self._run_single_pass(
                    model=model,
                    processor=processor,
                    device=device,
                    image=tile_img,
                    prompt=prompt,
                    threshold=threshold,
                    mask_threshold=mask_threshold,
                    torch_module=torch_module,
                )
                tile_area = float(tw * th)
                for cand in self._extract_candidates(t_post, np_module=np_module, offset_x=x0, offset_y=y0):
                    if cand["area"] < 0.25 * tile_area:
                        all_cands.append(cand)
        return all_cands

    @staticmethod
    def _deduplicate_candidates(all_cands: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Suppress overlapping detections across tile borders via box IoU and containment."""
        all_cands.sort(key=lambda c: c["score"], reverse=True)
        kept_cands: List[Dict[str, Any]] = []
        for cand in all_cands:
            bx1, by1, bx2, by2 = cand["box"]
            b_area = max(1.0, (bx2 - bx1) * (by2 - by1))
            duplicate = False
            for kept in kept_cands:
                kx1, ky1, kx2, ky2 = kept["box"]
                ix1, iy1 = max(bx1, kx1), max(by1, ky1)
                ix2, iy2 = min(bx2, kx2), min(by2, ky2)
                if ix2 > ix1 and iy2 > iy1:
                    inter = (ix2 - ix1) * (iy2 - iy1)
                    k_area = max(1.0, (kx2 - kx1) * (ky2 - ky1))
                    if inter / (b_area + k_area - inter) > 0.45 or inter / min(b_area, k_area) > 0.65:
                        duplicate = True
                        break
            if not duplicate:
                kept_cands.append(cand)
        return kept_cands

    @staticmethod
    def _render_annotated_image(
        image: Any,
        kept_cands: List[Dict[str, Any]],
        prompt: str,
        highlight_mode: HighlightMode,
        np_module: Any,
        image_cls: Any,
        draw_cls: Any,
        font_cls: Any,
    ) -> Tuple[Any, List[SegmentationInstance]]:
        """Composite colored masks, contours, and instance labels onto the source image."""
        width, height = image.size
        base_arr = np_module.asarray(image, dtype=np_module.float32).copy()
        instances: List[SegmentationInstance] = []
        centroids_to_label: List[Tuple[int, float, float, Tuple[int, int, int]]] = []

        for cand in kept_cands:
            local_mask = cand["mask"]
            ox, oy = cand["offset"]
            mh, mw = local_mask.shape
            full_mask = np_module.zeros((height, width), dtype=bool)
            full_mask[oy : oy + mh, ox : ox + mw] = local_mask
            area_px = int(full_mask.sum())
            if area_px == 0:
                continue

            inst_id = len(instances) + 1
            ys, xs = np_module.where(full_mask)
            cx, cy = round(float(xs.mean()), 1), round(float(ys.mean()), 1)
            instances.append(
                SegmentationInstance(
                    id=inst_id,
                    score=round(cand["score"], 4),
                    bbox_xyxy=[round(float(v), 1) for v in cand["box"]],
                    area_px=area_px,
                    centroid_xy=[cx, cy],
                )
            )

            color = _INSTANCE_PALETTE[(inst_id - 1) % len(_INSTANCE_PALETTE)]
            color_arr = np_module.asarray(color, dtype=np_module.float32)
            if highlight_mode in ("overlay", "masks"):
                alpha = 0.35 if highlight_mode == "overlay" else 0.50
                base_arr[full_mask] = (1.0 - alpha) * base_arr[full_mask] + alpha * color_arr
            if highlight_mode in ("overlay", "contours"):
                base_arr[_compute_mask_contour(full_mask, np_module)] = color_arr
            centroids_to_label.append((inst_id, cx, cy, color))

        annotated_img = image_cls.fromarray(np_module.clip(base_arr, 0, 255).astype(np_module.uint8))
        draw = draw_cls.Draw(annotated_img)
        font = font_cls.load_default()

        if len(centroids_to_label) <= 50:
            for inst_id, cx, cy, color in centroids_to_label:
                label = f"#{inst_id}"
                tx = max(4, min(width - 28, int(cx) - 8))
                ty = max(4, min(height - 16, int(cy) - 6))
                draw.rectangle([tx - 2, ty - 1, tx + 8 * len(label) + 2, ty + 12], fill=(15, 23, 42))
                draw.text((tx, ty), label, fill=color, font=font)
        else:
            for _, cx, cy, color in centroids_to_label:
                ix, iy = int(cx), int(cy)
                draw.ellipse([ix - 2, iy - 2, ix + 2, iy + 2], fill=color)
            badge = f"{prompt}: {len(instances)}"
            draw.rectangle([8, 8, 16 + 7 * len(badge), 26], fill=(15, 23, 42))
            draw.text((12, 11), badge, fill=(45, 212, 191), font=font)

        return annotated_img, instances

    async def segment_bytes(
        self,
        image_bytes: bytes,
        prompt: str,
        source_stem: str = "capture",
        threshold: Optional[float] = None,
        mask_threshold: Optional[float] = None,
        highlight_mode: HighlightMode = "overlay",
    ) -> SegmentationResult:
        """Run SAM 3 segmentation off the event loop via asyncio.to_thread."""
        return await asyncio.to_thread(
            self.segment_bytes_sync,
            image_bytes,
            prompt,
            source_stem,
            threshold,
            mask_threshold,
            highlight_mode,
        )


_default_engine: Optional[SegmentationEngine] = None
_engine_lock = threading.Lock()


def get_segmentation_engine() -> SegmentationEngine:
    """Return the shared SegmentationEngine singleton."""
    global _default_engine
    with _engine_lock:
        if _default_engine is None:
            _default_engine = SegmentationEngine()
        return _default_engine


async def segment_image_source(
    client: Any,
    save_dir: Path,
    prompt: str,
    image_path: Optional[str] = None,
    capture_id: Optional[str] = None,
    threshold: Optional[float] = None,
    highlight_mode: str = "overlay",
) -> Dict[str, Any]:
    """Resolve an image and segment it with SAM 3 in memory without saving to disk."""
    resolved_base = save_dir.expanduser().resolve()

    source = "live_snapshot"
    source_stem = "live_fov"

    if image_path:
        raw_p = Path(image_path).expanduser()
        if raw_p.is_absolute():
            candidate = raw_p.resolve()
            if not candidate.is_relative_to(resolved_base):
                raise PermissionError(f"Access denied: image path is outside capture directory: {image_path}")
            if not candidate.is_file():
                raise FileNotFoundError(f"Image file not found: {image_path}")
            target_file = candidate
        else:
            target_file = resolve_safe_capture_file(rel_path=image_path, base_dir=resolved_base)
        img_bytes = target_file.read_bytes()
        source = f"file:{target_file.relative_to(resolved_base).as_posix()}"
        source_stem = target_file.stem
    elif capture_id:
        cap = await client.captures.get(capture_id)
        fname = cap.name or f"{capture_id}.jpeg"
        img_bytes = await client.captures.download(capture_id, fname)
        source = f"capture:{capture_id}"
        source_stem = Path(fname).stem or capture_id
    else:
        img_bytes = await client.camera.get_snapshot()

    engine = get_segmentation_engine()
    result = await engine.segment_bytes(
        image_bytes=img_bytes,
        prompt=prompt,
        source_stem=source_stem,
        threshold=threshold,
        highlight_mode=highlight_mode,  # type: ignore[arg-type]
    )

    preview_bytes = get_preview_bytes(result.preview_id)
    inline_b64 = base64.b64encode(preview_bytes).decode("ascii") if preview_bytes else None

    resp: Dict[str, Any] = {
        "status": "success",
        "source": source,
        "preview_id": result.preview_id,
        "preview_url": f"/api/vision/preview/{result.preview_id}",
        "prompt": result.prompt,
        "model_id": result.model_id,
        "device": result.device,
        "highlight_mode": result.highlight_mode,
        "image_width": result.image_width,
        "image_height": result.image_height,
        "count": result.count,
        "instances": [inst.model_dump() for inst in result.instances],
        "suggested_filename": result.suggested_filename,
        "tags": result.tags,
        "saved_locally": False,
        "visual_attached": bool(inline_b64),
        "message": (
            f"Segmented {result.count} '{result.prompt}' instance(s) using {result.model_id}. "
            "The annotated overlay preview is attached in memory and has NOT been saved to disk."
        ),
    }
    if inline_b64:
        resp["_inline_image_b64"] = inline_b64
        resp["_inline_image_mime"] = "image/jpeg"
    return resp
