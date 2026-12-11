"""Local captured image catalog, tag persistence, and safe file resolution."""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from openflexure_agent.config import get_settings

METADATA_FILENAME = ".captures_metadata.json"
INTERNAL_SCRATCH_FILENAMES = {
    "live_stream_snapshot.jpeg",
    "medical_inspection_fov.jpeg",
}
SUPPORTED_IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".gif",
}


def resolve_capture_dir(capture_dir: Optional[str] = None, create: bool = False) -> Path:
    """Resolve the user's configured capture folder."""
    cfg = get_settings()
    raw = (capture_dir or cfg.default_capture_dir or "captures").strip() or "captures"
    folder = Path(raw).expanduser()
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


_HASHTAG_RE = re.compile(r"(?<![\w/#])#([^\W_][\w-]*(?:\.[\w-]+)*)", flags=re.UNICODE)


def normalize_tags(tags: Optional[Any]) -> List[str]:
    """Normalize tags from a list or comma-separated string into a clean deduplicated list (without leading '#')."""
    if not tags:
        return []
    raw_items: List[str] = []
    if isinstance(tags, str):
        raw_items = [part.strip() for part in tags.split(",")]
    elif isinstance(tags, (list, tuple, set)):
        for item in tags:
            if item is not None:
                raw_items.append(str(item).strip())
    seen = set()
    cleaned: List[str] = []
    for raw_t in raw_items:
        t = raw_t.lstrip("#").strip()
        if t and t not in seen:
            seen.add(t)
            cleaned.append(t)
    return cleaned


def extract_note_hashtags(notes: Optional[str]) -> List[str]:
    """Extract '#word' hashtags from written notes into a normalized, deduplicated list of tag names."""
    if not notes:
        return []
    matches = _HASHTAG_RE.findall(str(notes))
    return normalize_tags(matches)


def sanitize_capture_filename(
    filename: Optional[str],
    default_stem: Optional[str] = None,
    default_ext: str = ".jpeg",
) -> tuple[str, str]:
    """Sanitize a user-, agent-, or server-supplied capture filename into `(safe_stem, safe_filename)`.

    Strips directory components, Windows drive prefixes, `..` traversal sequences, leading dots,
    and illegal/control characters so writes can never escape the target capture directory.
    """
    fallback_stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (default_stem or f"capture_{int(time.time())}").strip()).strip(". ")
    if not fallback_stem:
        fallback_stem = f"capture_{int(time.time())}"

    raw = (filename or "").strip().replace("\\", "/")
    # Strip Windows drive prefix if present (e.g. 'C:foo' -> 'foo') and take final path segment
    if ":" in raw:
        raw = raw.split(":")[-1]
    basename = raw.split("/")[-1].strip()
    if basename in ("", ".", ".."):
        return fallback_stem, f"{fallback_stem}{default_ext}"

    # Check if basename already carries a supported image extension
    p = Path(basename)
    ext = p.suffix.lower() if p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS else default_ext
    raw_stem = basename[: -len(p.suffix)] if p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS else basename

    clean_stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw_stem)
    clean_stem = re.sub(r"\.{2,}", "_", clean_stem).strip(". ")
    if not clean_stem:
        clean_stem = fallback_stem

    return clean_stem, f"{clean_stem}{ext}"


def safe_capture_dest_path(base_dir: Path, filename: Optional[str], default_stem: Optional[str] = None) -> tuple[str, str, Path]:
    """Return `(safe_stem, safe_filename, resolved_dest_path)` guaranteed inside `base_dir`."""
    resolved_base = base_dir.expanduser().resolve()
    resolved_base.mkdir(parents=True, exist_ok=True)
    stem, cname = sanitize_capture_filename(filename, default_stem=default_stem)
    dest = (resolved_base / cname).resolve()
    if not dest.is_relative_to(resolved_base):
        raise PermissionError(f"Capture destination escapes capture directory: {filename}")
    return stem, cname, dest


def _load_metadata_index(base_dir: Path) -> Dict[str, Dict[str, Any]]:
    meta_file = base_dir / METADATA_FILENAME
    if not meta_file.is_file():
        return {}
    try:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("captures"), dict):
            return data["captures"]
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _save_metadata_index(base_dir: Path, entries: Dict[str, Dict[str, Any]]) -> None:
    base_dir.mkdir(parents=True, exist_ok=True)
    meta_file = base_dir / METADATA_FILENAME
    payload = {"version": 1, "captures": entries}
    meta_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def record_capture_metadata(
    base_dir: Path,
    image_path: Path,
    tags: Optional[Any] = None,
    annotations: Optional[Dict[str, Any]] = None,
    notes: Optional[str] = None,
) -> None:
    """Persist tags, annotations, and written notes for a saved capture inside `<base_dir>/.captures_metadata.json`."""
    try:
        resolved_base = base_dir.expanduser().resolve()
        resolved_img = image_path.expanduser().resolve()
        rel_posix = resolved_img.relative_to(resolved_base).as_posix()
    except Exception:
        rel_posix = image_path.name

    clean_tags = normalize_tags(tags)
    clean_annotations = dict(annotations) if isinstance(annotations, dict) else {}

    try:
        entries = _load_metadata_index(base_dir)
        existing = entries.get(rel_posix) if isinstance(entries.get(rel_posix), dict) else {}
        preserved_notes = str(existing.get("notes") or "")
        clean_notes = (
            str(notes).replace("\r\n", "\n").replace("\x00", "").strip()
            if notes is not None
            else preserved_notes
        )
        if notes is not None:
            clean_tags = normalize_tags(clean_tags + extract_note_hashtags(clean_notes))
        entries[rel_posix] = {
            "tags": clean_tags,
            "annotations": clean_annotations,
            "notes": clean_notes,
            "updated_at": time.time(),
        }
        _save_metadata_index(base_dir, entries)
    except Exception:
        pass


def update_capture_notes(
    rel_path: str,
    notes: Optional[str],
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Update or clear written user notes for an existing capture and attach any `#hashtag` words as tags."""
    folder = (base_dir if base_dir is not None else resolve_capture_dir(create=False)).expanduser().resolve()
    target_file = resolve_safe_capture_file(rel_path=rel_path, base_dir=folder)
    rel_posix = target_file.relative_to(folder).as_posix()

    clean_notes = str(notes or "").replace("\r\n", "\n").replace("\x00", "").strip()
    note_hashtags = extract_note_hashtags(clean_notes)
    entries = _load_metadata_index(folder)
    existing = entries.get(rel_posix)

    if isinstance(existing, dict):
        existing_tags = normalize_tags(existing.get("tags")) if "tags" in existing else _extract_embedded_jpeg_tags(target_file)
        annotations = dict(existing.get("annotations")) if isinstance(existing.get("annotations"), dict) else {}
    else:
        existing_tags = _extract_embedded_jpeg_tags(target_file)
        annotations = {}

    merged_tags = normalize_tags(existing_tags + note_hashtags)
    updated_at = time.time()
    entries[rel_posix] = {
        "tags": merged_tags,
        "annotations": annotations,
        "notes": clean_notes,
        "updated_at": updated_at,
    }
    _save_metadata_index(folder, entries)

    return {
        "path": rel_posix,
        "name": target_file.name,
        "tags": merged_tags,
        "annotations": annotations,
        "notes": clean_notes,
        "updated_at": updated_at,
    }


def delete_capture_tag(
    rel_path: str,
    tag: str,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Delete an attached tag from a capture in `<base_dir>/.captures_metadata.json`."""
    folder = (base_dir if base_dir is not None else resolve_capture_dir(create=False)).expanduser().resolve()
    target_file = resolve_safe_capture_file(rel_path=rel_path, base_dir=folder)
    rel_posix = target_file.relative_to(folder).as_posix()

    clean_target_tag = str(tag or "").strip().lstrip("#").strip()
    entries = _load_metadata_index(folder)
    existing = entries.get(rel_posix)

    if isinstance(existing, dict):
        existing_tags = normalize_tags(existing.get("tags")) if "tags" in existing else _extract_embedded_jpeg_tags(target_file)
        annotations = dict(existing.get("annotations")) if isinstance(existing.get("annotations"), dict) else {}
        current_notes = str(existing.get("notes") or "")
    else:
        existing_tags = _extract_embedded_jpeg_tags(target_file)
        annotations = {}
        current_notes = ""

    remaining_tags = [t for t in existing_tags if t != clean_target_tag]

    # If the deleted tag also appeared as `#tag` in saved notes, strip its '#' prefix so re-saving notes does not re-attach it
    if clean_target_tag and current_notes:
        current_notes = re.sub(
            rf"(?<![\w/#])#({re.escape(clean_target_tag)})(?![\w-])",
            r"\1",
            current_notes,
            flags=re.UNICODE,
        )

    updated_at = time.time()
    entries[rel_posix] = {
        "tags": remaining_tags,
        "annotations": annotations,
        "notes": current_notes,
        "updated_at": updated_at,
    }
    _save_metadata_index(folder, entries)

    return {
        "path": rel_posix,
        "name": target_file.name,
        "tags": remaining_tags,
        "annotations": annotations,
        "notes": current_notes,
        "updated_at": updated_at,
    }


def _extract_embedded_jpeg_tags(file_path: Path) -> List[str]:
    """Best-effort extraction of `"tags": [...]` from OpenFlexure EXIF UserComment / JPEG header segments."""
    if file_path.suffix.lower() not in (".jpg", ".jpeg"):
        return []
    try:
        with file_path.open("rb") as fh:
            header = fh.read(65536)
        text_chunk = header.decode("utf-8", errors="ignore")
        for match in re.finditer(r'"tags"\s*:\s*\[([^\]]*)\]', text_chunk):
            arr_text = f"[{match.group(1)}]"
            try:
                parsed = json.loads(arr_text)
                if isinstance(parsed, list):
                    return normalize_tags(parsed)
            except Exception:
                continue
    except Exception:
        pass
    return []


def list_local_captures(base_dir: Optional[Path] = None) -> Dict[str, Any]:
    """List all captured images in the user's configured capture folder (including scan subfolders)."""
    folder = base_dir if base_dir is not None else resolve_capture_dir(create=False)
    display_folder = str(folder)

    if not folder.exists() or not folder.is_dir():
        return {
            "folder": display_folder,
            "folder_resolved": str(folder.resolve()) if folder.exists() else display_folder,
            "count": 0,
            "all_tags": [],
            "captures": [],
        }

    resolved_root = folder.resolve()
    meta_entries = _load_metadata_index(resolved_root)
    items: List[Dict[str, Any]] = []
    all_tags_set = set()

    for file_path in resolved_root.rglob("*"):
        if not file_path.is_file():
            continue
        if file_path.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
            continue

        try:
            rel_parts = file_path.relative_to(resolved_root).parts
        except Exception:
            continue

        # Skip hidden files or hidden directories
        if any(part.startswith(".") for part in rel_parts):
            continue

        rel_posix = "/".join(rel_parts)

        # Skip internal live vision scratch files unless explicitly recorded as a user capture
        if len(rel_parts) == 1 and file_path.name in INTERNAL_SCRATCH_FILENAMES and rel_posix not in meta_entries:
            continue

        try:
            st = file_path.stat()
        except OSError:
            continue

        entry = meta_entries.get(rel_posix)
        if isinstance(entry, dict):
            tags = normalize_tags(entry.get("tags")) if "tags" in entry else _extract_embedded_jpeg_tags(file_path)
            annotations = entry.get("annotations") if isinstance(entry.get("annotations"), dict) else {}
            notes = str(entry.get("notes") or "")
        else:
            tags = _extract_embedded_jpeg_tags(file_path)
            annotations = {}
            notes = ""

        for t in tags:
            all_tags_set.add(t)

        subfolder = "/".join(rel_parts[:-1]) if len(rel_parts) > 1 else ""
        mtime_ms = int(st.st_mtime * 1000)
        encoded_path = urllib.parse.quote(rel_posix, safe="")

        items.append({
            "path": rel_posix,
            "name": file_path.name,
            "subfolder": subfolder,
            "size_bytes": st.st_size,
            "modified_at": st.st_mtime,
            "tags": tags,
            "annotations": annotations,
            "notes": notes,
            "url": f"/api/captures/file?path={encoded_path}&v={mtime_ms}",
        })

    items.sort(key=lambda x: x["modified_at"], reverse=True)

    return {
        "folder": display_folder,
        "folder_resolved": str(resolved_root),
        "count": len(items),
        "all_tags": sorted(all_tags_set, key=str.lower),
        "captures": items,
    }


def resolve_safe_capture_file(rel_path: str, base_dir: Optional[Path] = None) -> Path:
    """Resolve a relative capture path safely within the configured capture folder."""
    if not rel_path or not rel_path.strip():
        raise FileNotFoundError("Empty capture path")

    folder = (base_dir if base_dir is not None else resolve_capture_dir(create=False)).resolve()
    candidate = (folder / rel_path.lstrip("/\\")).resolve()

    if not candidate.is_relative_to(folder):
        raise PermissionError("Capture path escapes configured capture folder")

    if not candidate.is_file() or candidate.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        raise FileNotFoundError(f"Capture image not found: {rel_path}")

    return candidate


def delete_local_capture(rel_path: str, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Delete a captured image file inside the configured capture folder, remove its metadata entry, and prune empty subfolders."""
    folder = (base_dir if base_dir is not None else resolve_capture_dir(create=False)).expanduser().resolve()
    target_file = resolve_safe_capture_file(rel_path=rel_path, base_dir=folder)
    rel_posix = target_file.relative_to(folder).as_posix()

    target_file.unlink()

    entries = _load_metadata_index(folder)
    if rel_posix in entries:
        entries.pop(rel_posix, None)
        _save_metadata_index(folder, entries)

    # Prune now-empty parent subfolder(s) up to (but never including) the root capture folder
    deleted_folders: List[str] = []
    parent = target_file.parent
    while parent != folder and parent.is_relative_to(folder):
        try:
            if any(parent.iterdir()):
                break
            rel_folder = parent.relative_to(folder).as_posix()
            parent.rmdir()
            deleted_folders.append(rel_folder)
        except OSError:
            break
        parent = parent.parent

    return {
        "path": rel_posix,
        "name": target_file.name,
        "deleted": True,
        "deleted_folders": deleted_folders,
    }
