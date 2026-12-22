"""Adapters for the isolated OCR benchmark.

Every adapter returns the PaddleOCR-VL page-JSON layout::

    {
      "status": "success",
      "page": 1,
      "result": [
        {"res": {"parsing_res_list": [
            {"block_label": "text", "block_bbox": [x0, y0, x1, y1], "block_content": "..."},
            ...
        ]}}
      ]
    }

Supported adapter types (models.yaml -> ``type``):
  * ``paddle``  - local PaddleOCRVL pipeline (``pipeline_version`` e.g. "v1.6").
  * ``openai``  - any OpenAI-compatible chat-completions server (vLLM / SGLang).
  * ``command`` - CLI that prints markdown/HTML/JSON for one image path.
  * ``replay``  - replay saved page outputs (tests / offline scoring).

This module never writes bytecode caches (``sys.dont_write_bytecode``) and never
touches the product backend/frontend folders.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_ADAPTER_TYPES = {"paddle", "openai", "command", "replay"}

# ---------------------------------------------------------------------------
# Markdown / HTML -> PaddleOCR-VL blocks
# ---------------------------------------------------------------------------

_PIPE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_IMAGE_RE = re.compile(r"^!\[[^\]]*\]\([^)]*\)\s*$")
_LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def _clean_cell(cell: str) -> str:
    cell = cell.strip()
    cell = re.sub(r"\s+", " ", cell)
    return cell.replace("<", "&lt;").replace(">", "&gt;")


def _split_pipe_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    # Allow escaped pipes inside cells.
    placeholder = "\x00"
    line = line.replace(r"\|", placeholder)
    cells = [c.replace(placeholder, "|").strip() for c in line.split("|")]
    return cells


def _pipe_table_to_html(lines: list[str]) -> str:
    rows = [_split_pipe_row(line) for line in lines]
    # Drop the separator row (---) if present.
    rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", cell.strip() or "-") for cell in r)]
    if not rows:
        return "<table></table>"
    html_rows = []
    for idx, cells in enumerate(rows):
        tag = "th" if idx == 0 else "td"
        tds = "".join(f"<{tag}>{_clean_cell(c)}</{tag}>" for c in cells)
        html_rows.append(f"<tr>{tds}</tr>")
    header = html_rows[0]
    body = "".join(html_rows[1:])
    if body:
        return f"<table><thead>{header}</thead><tbody>{body}</tbody></table>"
    return f"<table>{header}</table>"


def _make_block(label: str, content: str, index: int) -> dict[str, Any]:
    return {
        "block_label": label,
        "block_bbox": [0, index * 10, 0, index * 10],
        "block_content": content,
        "block_id": index,
        "block_order": index + 1,
    }


def markdown_to_blocks(text: str) -> list[dict[str, Any]]:
    """Convert markdown (possibly containing HTML) into PaddleOCR-VL blocks.

    - HTML ``<table>...</table>`` blocks are kept as ``table`` blocks.
    - Pipe tables are converted to HTML ``<table>...</table>`` and become
      ``table`` blocks.
    - Headings become ``doc_title`` (H1) / ``paragraph_title`` (H2+).
    - Fenced/``$$`` formulas become ``formula`` blocks.
    - Markdown images become ``image`` blocks.
    - Remaining prose becomes ``text`` blocks.
    """
    if not text:
        return []
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    blocks: list[dict[str, Any]] = []
    para: list[str] = []
    i = 0
    n = len(lines)

    def flush_para() -> None:
        nonlocal para
        if not para:
            return
        content = "\n".join(line.rstrip() for line in para).strip()
        if content:
            blocks.append(_make_block("text", content, len(blocks)))
        para = []

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Blank line -> end of paragraph.
        if not stripped:
            flush_para()
            i += 1
            continue

        # Fenced code block.
        if stripped.startswith("```"):
            flush_para()
            fence_lang = stripped[3:].strip().lower()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1  # skip closing fence
            content = "\n".join(code_lines).strip("\n")
            label = "formula" if fence_lang in {"latex", "math", "formula"} else "text"
            if content:
                blocks.append(_make_block(label, content, len(blocks)))
            continue

        # Raw HTML table.
        if stripped.lower().startswith("<table"):
            flush_para()
            table_lines = []
            while i < n:
                table_lines.append(lines[i])
                if "</table>" in lines[i].lower():
                    i += 1
                    break
                i += 1
            html_table = "\n".join(table_lines).strip()
            blocks.append(_make_block("table", html_table, len(blocks)))
            continue

        # Display math block $$ ... $$.
        if stripped.startswith("$$"):
            flush_para()
            math_lines = []
            if stripped.endswith("$$") and len(stripped) > 2:
                math_lines.append(stripped[2:-2])
                i += 1
            else:
                math_lines.append(stripped[2:])
                i += 1
                while i < n and not lines[i].strip().endswith("$$"):
                    math_lines.append(lines[i])
                    i += 1
                if i < n:
                    math_lines.append(lines[i].strip()[:-2])
                    i += 1
            content = "\n".join(math_lines).strip()
            if content:
                blocks.append(_make_block("formula", content, len(blocks)))
            continue

        # Heading.
        match = _HEADING_RE.match(stripped)
        if match:
            flush_para()
            level = len(match.group(1))
            label = "doc_title" if level == 1 else "paragraph_title"
            blocks.append(_make_block(label, match.group(2).strip(), len(blocks)))
            i += 1
            continue

        # Pipe table: current line has '|' and the next line is a separator.
        if "|" in stripped and i + 1 < n and _PIPE_SEP_RE.match(lines[i + 1]):
            flush_para()
            table_lines = []
            j = i
            while j < n and "|" in lines[j] and lines[j].strip():
                table_lines.append(lines[j])
                j += 1
            blocks.append(
                _make_block("table", _pipe_table_to_html(table_lines), len(blocks))
            )
            i = j
            continue

        # Markdown image.
        if _IMAGE_RE.match(stripped):
            flush_para()
            blocks.append(_make_block("image", stripped, len(blocks)))
            i += 1
            continue

        # List item or plain paragraph line.
        para.append(line)
        i += 1

    flush_para()
    return blocks


def page_json_from_blocks(blocks: list[dict[str, Any]], page: int = 1) -> dict[str, Any]:
    """Wrap blocks in the PaddleOCR-VL page-JSON layout."""
    return {
        "status": "success",
        "page": int(page),
        "result": [{"res": {"parsing_res_list": blocks}}],
    }


def markdown_to_page_json(text: str, page: int = 1) -> dict[str, Any]:
    """Convenience: markdown -> page JSON."""
    return page_json_from_blocks(markdown_to_blocks(text), page=page)


def parsing_res_list(page_json: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract ``parsing_res_list`` from any supported Paddle-like JSON."""
    if not isinstance(page_json, dict):
        return []
    # Already wrapped: {"result": [{"res": {"parsing_res_list": [...]}}]}
    result = page_json.get("result")
    if isinstance(result, list) and result:
        first = result[0]
        if isinstance(first, dict):
            res = first.get("res", first)
            if isinstance(res, dict) and isinstance(res.get("parsing_res_list"), list):
                return res["parsing_res_list"]
    # Direct paddlex JSON: {"parsing_res_list": [...]}
    if isinstance(page_json.get("parsing_res_list"), list):
        return page_json["parsing_res_list"]
    return []


def page_json_text(page_json: dict[str, Any]) -> str:
    """Join all ``block_content`` values in reading order."""
    blocks = parsing_res_list(page_json)
    parts = []
    for block in blocks:
        if isinstance(block, dict):
            content = block.get("block_content")
            if content is not None and str(content).strip():
                parts.append(str(content))
    return "\n".join(parts)


def normalize_to_page_json(obj: Any, page: int = 1) -> dict[str, Any] | None:
    """Try to interpret *obj* as PaddleOCR-VL page JSON.

    Accepts the wrapper layout, direct ``parsing_res_list`` dicts and raw
    PaddleOCR result lists (``[{"res": {...}}]`` or ``[{"parsing_res_list": [...]}]``).
    Returns ``None`` when the object does not look like OCR page JSON.
    """
    if isinstance(obj, dict):
        # Wrapper layout already.
        if isinstance(obj.get("result"), list) and obj.get("result"):
            first = obj["result"][0]
            if isinstance(first, dict) and (
                isinstance(first.get("res"), dict) or "parsing_res_list" in first
            ):
                out = dict(obj)
                out.setdefault("status", "success")
                out.setdefault("page", page)
                return out
        if isinstance(obj.get("parsing_res_list"), list):
            return page_json_from_blocks(obj["parsing_res_list"], page=page)
        # Sometimes wrapped as {"res": {"parsing_res_list": [...]}}
        res = obj.get("res")
        if isinstance(res, dict) and isinstance(res.get("parsing_res_list"), list):
            return page_json_from_blocks(res["parsing_res_list"], page=page)
    if isinstance(obj, list) and obj:
        first = obj[0]
        if isinstance(first, dict):
            res = first.get("res", first)
            if isinstance(res, dict) and isinstance(res.get("parsing_res_list"), list):
                return {
                    "status": "success",
                    "page": int(page),
                    "result": [{"res": {"parsing_res_list": res["parsing_res_list"]}}],
                }
    return None


def paddle_result_to_page_json(result_json: Any, page: int = 1) -> dict[str, Any]:
    """Convert the JSON object returned by PaddleOCRVL ``res.json`` to page JSON."""
    normalized = normalize_to_page_json(result_json, page=page)
    if normalized is not None:
        return normalized
    raise ValueError(
        "PaddleOCR result JSON did not contain parsing_res_list: "
        f"keys={sorted(result_json.keys()) if isinstance(result_json, dict) else type(result_json)}"
    )


# ---------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------


class AdapterError(RuntimeError):
    pass


def _resolve_python(cfg: dict[str, Any], base_dir: Path) -> str:
    """Resolve cfg['python'] relative to model_bench/; default to this interpreter."""
    raw = cfg.get("python")
    if not raw:
        return sys.executable
    candidate = Path(str(raw))
    if not candidate.is_absolute():
        relative = Path(base_dir) / candidate
        if relative.exists():
            candidate = relative
    return str(candidate)


class BaseAdapter:
    type_name = "base"

    def __init__(self, name: str, cfg: dict[str, Any], base_dir: Path):
        self.name = name
        self.cfg = cfg or {}
        self.base_dir = Path(base_dir)

    def run_page(self, image_path: Path, page_no: int = 1) -> dict[str, Any]:
        """Run the model on one image. Returns a dict with page_json/raw_text/etc."""
        raise NotImplementedError

    # Convenience used by bench.py; do not override in subclasses.
    def _result(
        self,
        page_json: dict[str, Any],
        raw_text: str,
        seconds: float,
        error: str | None = None,
    ) -> dict[str, Any]:
        blocks = parsing_res_list(page_json)
        return {
            "page_json": page_json,
            "raw_text": raw_text,
            "block_count": len(blocks),
            "seconds": float(seconds),
            "error": error,
        }


class ReplayAdapter(BaseAdapter):
    """Read precomputed outputs from a local directory.

    Looks for ``{dir}/page_{page:03d}.json`` or ``.md``/``.txt``/``.html``.
    A fixed ``file`` config overrides the lookup (used for single-page tests).
    """

    type_name = "replay"

    def __init__(self, name: str, cfg: dict[str, Any], base_dir: Path):
        super().__init__(name, cfg, base_dir)
        directory = self.cfg.get("dir") or self.cfg.get("path")
        if directory:
            p = Path(str(directory))
            self.dir = p if p.is_absolute() else (self.base_dir / p)
        else:
            self.dir = self.base_dir

    def _candidates(self, image_path: Path, page_no: int) -> list[Path]:
        fixed = self.cfg.get("file")
        if fixed:
            p = Path(str(fixed))
            return [p if p.is_absolute() else (self.base_dir / p)]
        return [
            self.dir / f"page_{page_no:03d}.json",
            self.dir / f"page_{page_no:03d}.md",
            self.dir / f"page_{page_no:03d}.html",
            self.dir / f"page_{page_no:03d}.txt",
            self.dir / f"{image_path.stem}.json",
            self.dir / f"{image_path.stem}.md",
        ]

    def run_page(self, image_path: Path, page_no: int = 1) -> dict[str, Any]:
        t0 = time.perf_counter()
        for candidate in self._candidates(Path(image_path), page_no):
            if candidate.exists() and candidate.is_file():
                raw = candidate.read_text(encoding="utf-8", errors="replace")
                if candidate.suffix.lower() == ".json":
                    try:
                        obj = json.loads(raw)
                    except json.JSONDecodeError:
                        obj = None
                    page_json = normalize_to_page_json(obj, page=page_no) if obj is not None else None
                    if page_json is not None:
                        return self._result(
                            page_json,
                            page_json_text(page_json) or raw[:300],
                            time.perf_counter() - t0,
                        )
                page_json = markdown_to_page_json(raw, page=page_no)
                return self._result(page_json, raw, time.perf_counter() - t0)
        raise AdapterError(
            f"replay adapter '{self.name}' found no output for page {page_no} in {self.dir}"
        )


class CommandAdapter(BaseAdapter):
    """Run an external CLI that prints markdown, HTML or page JSON for one image.

    ``command`` may be a list or a shell-like string. Placeholders:
    ``{image}``, ``{page}``, ``{python}``, ``{prompt}``.
    """

    type_name = "command"

    def _command_parts(self, image_path: Path, page_no: int) -> list[str]:
        command = self.cfg.get("command")
        if not command:
            raise AdapterError(f"command adapter '{self.name}' has no 'command' configured")
        python_exe = _resolve_python(self.cfg, self.base_dir)
        prompt = str(self.cfg.get("prompt") or "")
        values = {
            "{image}": str(image_path),
            "{page}": str(page_no),
            "{python}": python_exe,
            "{prompt}": prompt,
        }
        if isinstance(command, str):
            expanded = command
            for key, value in values.items():
                expanded = expanded.replace(key, value)
            return shlex.split(expanded)
        parts = []
        for part in command:
            text = str(part)
            for key, value in values.items():
                text = text.replace(key, value)
            parts.append(text)
        return parts

    def run_page(self, image_path: Path, page_no: int = 1) -> dict[str, Any]:
        t0 = time.perf_counter()
        parts = self._command_parts(Path(image_path), page_no)
        cwd = self.cfg.get("cwd")
        if cwd:
            cwd_path = Path(str(cwd))
            if not cwd_path.is_absolute():
                cwd_path = self.base_dir / cwd_path
        else:
            cwd_path = self.base_dir
        env = os.environ.copy()
        for key, value in (self.cfg.get("env") or {}).items():
            env[str(key)] = str(value)
        timeout = self.cfg.get("timeout", 1800)
        try:
            proc = subprocess.run(
                parts,
                cwd=str(cwd_path),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise AdapterError(f"command not found: {parts[0]} ({exc})") from exc
        except subprocess.TimeoutExpired as exc:
            raise AdapterError(f"command timed out after {timeout}s: {parts}") from exc
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()[-2000:]
            raise AdapterError(
                f"command failed (exit {proc.returncode}): {parts}\nSTDERR:\n{stderr}"
            )
        raw = (proc.stdout or "").strip()
        seconds = time.perf_counter() - t0
        if not raw:
            raise AdapterError(f"command produced empty stdout: {parts}")

        # Try JSON first, then markdown/HTML.
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            obj = None
        if obj is not None:
            page_json = normalize_to_page_json(obj, page=page_no)
            if page_json is not None:
                return self._result(page_json, page_json_text(page_json), seconds)
        page_json = markdown_to_page_json(raw, page=page_no)
        return self._result(page_json, raw, seconds)


class OpenAIAdapter(BaseAdapter):
    """Call an OpenAI-compatible ``/chat/completions`` endpoint with one image."""

    type_name = "openai"

    def _base_url(self) -> str:
        base = str(self.cfg.get("base_url") or "").rstrip("/")
        if not base:
            raise AdapterError(f"openai adapter '{self.name}' has no base_url configured")
        return base

    def _payload(self, image_path: Path, prompt: str) -> dict[str, Any]:
        mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
        data = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{data}"},
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        ]
        payload: dict[str, Any] = {
            "model": str(self.cfg.get("model") or self.name),
            "messages": messages,
            "max_tokens": int(self.cfg.get("max_tokens", 4096)),
            "temperature": float(self.cfg.get("temperature", 0.0)),
        }
        extra_body = self.cfg.get("extra_body")
        if isinstance(extra_body, dict):
            payload.update(extra_body)
        return payload

    @staticmethod
    def _content_from_response(response_json: dict[str, Any]) -> str:
        try:
            content = response_json["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AdapterError(f"unexpected OpenAI response: {str(response_json)[:500]}") from exc
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
            content = "\n".join(parts)
        return str(content or "")

    def run_page(self, image_path: Path, page_no: int = 1) -> dict[str, Any]:
        t0 = time.perf_counter()
        prompt = str(self.cfg.get("prompt") or "")
        payload = self._payload(Path(image_path), prompt)
        url = f"{self._base_url()}/chat/completions"
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.cfg.get('api_key', 'EMPTY')}",
            },
            method="POST",
        )
        timeout = float(self.cfg.get("timeout", 600))
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1000] if exc.fp else ""
            raise AdapterError(f"HTTP {exc.code} from {url}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise AdapterError(f"cannot reach {url}: {exc}") from exc
        try:
            response_json = json.loads(body)
        except json.JSONDecodeError as exc:
            raise AdapterError(f"non-JSON response from {url}: {body[:500]}") from exc
        raw = self._content_from_response(response_json).strip()
        seconds = time.perf_counter() - t0
        page_json = markdown_to_page_json(raw, page=page_no)
        return self._result(page_json, raw, seconds)

    def model_info(self) -> Any:
        """Query ``/models`` for run manifest provenance; returns None on failure."""
        try:
            url = f"{self._base_url()}/models"
            req = urllib.request.Request(
                url,
                headers={"Authorization": f"Bearer {self.cfg.get('api_key', 'EMPTY')}"},
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                return json.loads(response.read().decode("utf-8", errors="replace"))
        except Exception:
            return None


class PaddleAdapter(BaseAdapter):
    """Local PaddleOCR-VL pipeline.

    When ``cfg['python']`` is configured, the helper ``run_paddle_one_image.py``
    is executed with that interpreter (so the model can live in its own venv).
    Otherwise the pipeline is imported in-process.
    """

    type_name = "paddle"

    def __init__(self, name: str, cfg: dict[str, Any], base_dir: Path):
        super().__init__(name, cfg, base_dir)
        self._pipeline = None

    def run_page(self, image_path: Path, page_no: int = 1) -> dict[str, Any]:
        version = str(self.cfg.get("pipeline_version") or "v1.6")
        python_exe = _resolve_python(self.cfg, self.base_dir) if self.cfg.get("python") else None
        if python_exe:
            helper = Path(__file__).resolve().parent / "run_paddle_one_image.py"
            cmd = [
                str(python_exe),
                str(helper),
                "--image",
                str(image_path),
                "--pipeline-version",
                version,
            ]
            t0 = time.perf_counter()
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.cfg.get("timeout", 1800))
            seconds = time.perf_counter() - t0
            if proc.returncode != 0:
                raise AdapterError(
                    f"PaddleOCR helper failed (exit {proc.returncode}):\n"
                    f"{proc.stderr[-2000:]}"
                )
            try:
                page_json = json.loads(proc.stdout)
            except json.JSONDecodeError as exc:
                raise AdapterError(
                    f"PaddleOCR helper printed non-JSON: {proc.stdout[:500]}"
                ) from exc
            if not isinstance(page_json, dict) or "result" not in page_json:
                page_json = paddle_result_to_page_json(page_json, page=page_no)
            page_json["page"] = int(page_no)
            return self._result(page_json, page_json_text(page_json), seconds)

        # In-process import. This mutates only this process; no files are written
        # by this benchmark into the product folders.
        t0 = time.perf_counter()
        try:
            from paddleocr import PaddleOCRVL  # type: ignore
        except Exception as exc:  # pragma: no cover - requires paddle env
            raise AdapterError(
                "paddleocr is not importable in this interpreter. Set 'python' in "
                "models.yaml to the PaddleOCR-VL venv interpreter, or run bench.py "
                "inside that venv. Original error: " + repr(exc)
            ) from exc
        if self._pipeline is None:
            self._pipeline = PaddleOCRVL(pipeline_version=version)
        results = self._pipeline.predict(input=str(image_path))
        page_jsons = []
        for item in results:
            data = getattr(item, "json", item)
            if callable(data):
                data = data()
            page_jsons.append(data)
        if not page_jsons:
            raise AdapterError("PaddleOCRVL returned no results")
        page_json = paddle_result_to_page_json(page_jsons[0], page=page_no)
        page_json["page"] = int(page_no)
        seconds = time.perf_counter() - t0
        return self._result(page_json, page_json_text(page_json), seconds)


def get_adapter(name: str, cfg: dict[str, Any], base_dir: Path) -> BaseAdapter:
    """Instantiate an adapter from a models.yaml entry."""
    cfg = cfg or {}
    adapter_type = str(cfg.get("type") or "").lower()
    if adapter_type not in _ADAPTER_TYPES:
        raise AdapterError(
            f"model '{name}' has unknown adapter type {adapter_type!r}; "
            f"expected one of {sorted(_ADAPTER_TYPES)}"
        )
    if adapter_type == "paddle":
        return PaddleAdapter(name, cfg, base_dir)
    if adapter_type == "openai":
        return OpenAIAdapter(name, cfg, base_dir)
    if adapter_type == "command":
        return CommandAdapter(name, cfg, base_dir)
    if adapter_type == "replay":
        return ReplayAdapter(name, cfg, base_dir)
    raise AdapterError(f"unhandled adapter type: {adapter_type}")


def load_models_yaml(path: str | Path) -> dict[str, dict[str, Any]]:
    """Load ``models.yaml`` and return the ``models`` mapping."""
    import yaml  # imported lazily to keep module import light

    path = Path(path)
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    models = data.get("models", data)
    if not isinstance(models, dict):
        raise ValueError(f"{path} does not contain a 'models' mapping")
    return models


__all__ = [
    "AdapterError",
    "BaseAdapter",
    "CommandAdapter",
    "OpenAIAdapter",
    "PaddleAdapter",
    "ReplayAdapter",
    "get_adapter",
    "load_models_yaml",
    "markdown_to_blocks",
    "markdown_to_page_json",
    "normalize_to_page_json",
    "page_json_from_blocks",
    "page_json_text",
    "paddle_result_to_page_json",
    "parsing_res_list",
]
