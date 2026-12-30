import argparse
import json
import time
import subprocess
from pathlib import Path

import pymupdf
from paddleocr import PaddleOCRVL


def gpu_memory():
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits"
            ],
            capture_output=True,
            text=True,
            check=True
        )
        return result.stdout.strip()
    except Exception:
        return "GPU information unavailable"


def render_pdf(pdf_path, image_dir, dpi):
    image_dir.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(pdf_path)
    image_paths = []

    for index, page in enumerate(doc):
        image_path = image_dir / f"page_{index + 1:03d}.png"

        pix = page.get_pixmap(
            dpi=dpi,
            colorspace=pymupdf.csRGB,
            alpha=False
        )

        pix.save(str(image_path))
        image_paths.append(image_path)

    doc.close()
    return image_paths


def safe_save(method, path):
    if not callable(method):
        return False

    try:
        method(save_path=str(path))
        return True
    except Exception as exc:
        print(f"Save warning: {exc}")
        return False


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--pdf", required=True)
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--device", default="gpu:0")
    parser.add_argument("--layout-deform", action="store_true")
    parser.add_argument("--output", default=None)

    args = parser.parse_args()

    pdf_path = Path(args.pdf).resolve()

    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)

    if args.batch_size < 1:
        raise ValueError("Batch size must be at least 1")

    if args.output:
        output_dir = Path(args.output).resolve()
    else:
        output_dir = Path(
            f"vl18_optimized_test_{int(time.time())}"
        ).resolve()

    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(
            f"Output folder is not empty: {output_dir}"
        )

    output_dir.mkdir(parents=True, exist_ok=True)

    input_dir = output_dir / "input_pages"
    result_dir = output_dir / "results"
    markdown_dir = output_dir / "markdown"
    visual_dir = output_dir / "visualizations"

    for folder in [
        input_dir, result_dir, markdown_dir, visual_dir
    ]:
        folder.mkdir(parents=True, exist_ok=True)

    print("\nInitializing PaddleOCR-VL 1.8...")
    print("Device:", args.device)
    print("DPI:", args.dpi)
    print("Batch size:", args.batch_size)
    print("GPU:", gpu_memory())

    init_start = time.time()

    pipeline = PaddleOCRVL(
        pipeline_version="v1.8",
        device=args.device,
        use_doc_orientation_classify=True,
        use_doc_unwarping=True,
        use_layout_detection=True,
        use_ocr_for_image_block=True,
        use_seal_recognition=True,
        format_block_content=True,
        markdown_ignore_labels=[],
    )

    initialization_time = round(time.time() - init_start, 2)

    print("Initialization time:", initialization_time)

    render_start = time.time()

    image_paths = render_pdf(
        pdf_path,
        input_dir,
        args.dpi
    )

    render_time = round(time.time() - render_start, 2)

    print("\nPages:", len(image_paths))
    print("Rendering time:", render_time)

    page_results = []
    errors = []
    inference_start = time.time()

    for start in range(0, len(image_paths), args.batch_size):
        batch_paths = image_paths[
            start:start + args.batch_size
        ]

        batch_start = time.time()

        print(
            f"\nProcessing pages "
            f"{start + 1} to {start + len(batch_paths)}"
        )

        try:
            results = pipeline.predict(
                input=[str(p) for p in batch_paths],
                use_layout_deform=args.layout_deform
            )

            results = list(results)

            if len(results) != len(batch_paths):
                raise RuntimeError(
                    f"Expected {len(batch_paths)} results, "
                    f"received {len(results)}"
                )

            for offset, result in enumerate(results):
                page_number = start + offset + 1

                page_json_dir = result_dir / f"page_{page_number:03d}"
                page_md_dir = markdown_dir / f"page_{page_number:03d}"
                page_img_dir = visual_dir / f"page_{page_number:03d}"

                for folder in [
                    page_json_dir, page_md_dir, page_img_dir
                ]:
                    folder.mkdir(parents=True, exist_ok=True)

                data = result.json

                if callable(data):
                    data = data()

                if not isinstance(data, dict):
                    raise TypeError(
                        f"Unexpected result type: {type(data)}"
                    )

                output_data = {
                    "status": "success",
                    "source_pdf": pdf_path.name,
                    "page": page_number,
                    "dpi": args.dpi,
                    "pipeline_version": "v1.8",
                    "device": args.device,
                    "batch_size": args.batch_size,
                    "layout_deform": args.layout_deform,
                    "result": data
                }

                json_path = (
                    result_dir / f"page_{page_number:03d}.json"
                )

                json_path.write_text(
                    json.dumps(
                        output_data,
                        ensure_ascii=False,
                        indent=2,
                        default=str
                    ),
                    encoding="utf-8"
                )

                json_saved = safe_save(
                    getattr(result, "save_to_json", None),
                    page_json_dir
                )

                markdown_saved = safe_save(
                    getattr(result, "save_to_markdown", None),
                    page_md_dir
                )

                image_saved = safe_save(
                    getattr(result, "save_to_img", None),
                    page_img_dir
                )

                page_results.append({
                    "page": page_number,
                    "status": "success",
                    "json_saved": True,
                    "native_json_saved": json_saved,
                    "markdown_saved": markdown_saved,
                    "visualization_saved": image_saved
                })

                print(f"Page {page_number}: SUCCESS")

        except Exception as exc:
            error = {
                "batch_start_page": start + 1,
                "error": str(exc)
            }

            errors.append(error)
            print("Batch failed:", exc)

        print("Batch time:", round(time.time() - batch_start, 2))

    total_inference_time = round(
        time.time() - inference_start, 2
    )

    summary = {
        "source_pdf": str(pdf_path),
        "pipeline_version": "v1.8",
        "dpi": args.dpi,
        "device": args.device,
        "batch_size": args.batch_size,
        "layout_deform": args.layout_deform,
        "total_pages": len(image_paths),
        "successful_pages": len(page_results),
        "failed_batches": len(errors),
        "initialization_time_seconds": initialization_time,
        "render_time_seconds": render_time,
        "inference_time_seconds": total_inference_time,
        "total_time_seconds": round(
            initialization_time +
            render_time +
            total_inference_time, 2
        ),
        "gpu_memory_after_inference": gpu_memory(),
        "pages": page_results,
        "errors": errors
    }

    summary_path = output_dir / "benchmark_summary.json"

    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print("\n" + "=" * 50)
    print("PADDLEOCR-VL 1.8 TEST SUMMARY")
    print("=" * 50)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print("\nOutput:", output_dir)


if __name__ == "__main__":
    main()