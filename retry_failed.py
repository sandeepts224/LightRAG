#!/usr/bin/env python
"""
Retry ingestion of all PWS documents using docling parser (handles PDF + DOCX natively).
Run this after process_folder.py fails due to MinerU/LibreOffice issues.

Usage:
    .venv-mineru\\Scripts\\python.exe retry_failed.py
"""

import os
import json
import asyncio
import logging
import logging.config
from pathlib import Path
from datetime import datetime

import sys

# Add venv Scripts to PATH so mineru/docling CLI commands are found by RAGAnything
_venv_scripts = str(Path(__file__).parent / ".venv-mineru" / "Scripts")
if _venv_scripts not in os.environ.get("PATH", ""):
    os.environ["PATH"] = _venv_scripts + os.pathsep + os.environ.get("PATH", "")

sys.path.append(str(Path(__file__).parent.parent))

from lightrag import LightRAG
from lightrag.llm.openai import openai_complete_if_cache, openai_embed
from lightrag.utils import EmbeddingFunc, logger, set_verbose_debug
from raganything import RAGAnything, RAGAnythingConfig

from dotenv import load_dotenv
load_dotenv(dotenv_path=".env", override=False)

FOLDER = r"C:\Users\tssan\Downloads\General\General\PWS\JV"
WORKING_DIR = "./data/rag_storage"
OUTPUT_DIR = "./output/pws_jv"

DOMAIN_SYSTEM_PROMPT = """You are an expert analyst extracting entities and relationships
from U.S. Government contract Performance Work Statements (PWS).

Domain context:
- These documents are PWS contracts won or pursued by AccelGov, a Joint Venture (JV)
  between 22nd Century Technologies (22CANS) and AGovX.
- Key entities: government agencies (Army, DHA, DISA, DFC, DHS, FEMA, DLA, DOI, IRS,
  NARA, NAWCAD, NCCIH, Treasury, USACE, USDA, USMC), contract vehicles, task orders,
  PWS sections, deliverables, labor categories, performance metrics.
- Extract relationships between agencies, requirements, labor categories, deliverables,
  and compliance standards (NIST, CMMC, FedRAMP, etc.).
"""


def configure_logging():
    log_file = os.path.abspath("retry_failed.log")
    print(f"\nLog: {log_file}\n")
    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {"format": "%(levelname)s: %(message)s"},
            "detailed": {"format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s"},
        },
        "handlers": {
            "console": {"formatter": "default", "class": "logging.StreamHandler", "stream": "ext://sys.stderr"},
            "file": {
                "formatter": "detailed",
                "class": "logging.handlers.RotatingFileHandler",
                "filename": log_file,
                "maxBytes": 10485760, "backupCount": 5, "encoding": "utf-8",
            },
        },
        "loggers": {
            "lightrag": {"handlers": ["console", "file"], "level": "INFO", "propagate": False},
        },
    })
    logger.setLevel(logging.INFO)


async def run():
    api_key = os.getenv("LLM_BINDING_API_KEY")
    base_url = os.getenv("LLM_BINDING_HOST")

    if not api_key:
        print("ERROR: LLM_BINDING_API_KEY not set in .env")
        return

    def llm_model_func(prompt, system_prompt=None, history_messages=[], **kwargs):
        combined = DOMAIN_SYSTEM_PROMPT + ("\n\n" + system_prompt if system_prompt else "")
        return openai_complete_if_cache(
            "gpt-5.4-nano", prompt,
            system_prompt=combined, history_messages=history_messages,
            api_key=api_key, base_url=base_url, **kwargs,
        )

    def vision_model_func(prompt, system_prompt=None, history_messages=[],
                           image_data=None, messages=None, **kwargs):
        if messages:
            return openai_complete_if_cache(
                "gpt-5.4-nano", "", system_prompt=None, history_messages=[],
                messages=messages, api_key=api_key, base_url=base_url, **kwargs,
            )
        elif image_data:
            return openai_complete_if_cache(
                "gpt-5.4-nano", "", system_prompt=None, history_messages=[],
                messages=[
                    {"role": "system", "content": system_prompt} if system_prompt else None,
                    {"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_data}"}},
                    ]} if image_data else {"role": "user", "content": prompt},
                ],
                api_key=api_key, base_url=base_url, **kwargs,
            )
        else:
            return llm_model_func(prompt, system_prompt, history_messages, **kwargs)

    embedding_func = EmbeddingFunc(
        embedding_dim=int(os.getenv("EMBEDDING_DIM", "3072")),
        max_token_size=8192,
        func=lambda texts: openai_embed.func(
            texts,
            model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-large"),
            api_key=api_key, base_url=base_url,
        ),
    )

    # Initialize LightRAG
    lightrag_instance = LightRAG(
        working_dir=WORKING_DIR,
        llm_model_func=llm_model_func,
        embedding_func=embedding_func,
        enable_llm_cache=True,
        enable_llm_cache_for_entity_extract=True,
    )
    await lightrag_instance.initialize_storages()

    # RAGAnything with docling parser (handles PDF + DOCX natively)
    config = RAGAnythingConfig(
        working_dir=WORKING_DIR,
        parser="docling",
        parse_method="auto",
        enable_image_processing=True,
        enable_table_processing=True,
        enable_equation_processing=True,
    )

    rag = RAGAnything(
        config=config,
        lightrag=lightrag_instance,
        llm_model_func=llm_model_func,
        vision_model_func=vision_model_func,
        embedding_func=embedding_func,
    )

    # Get all files
    extensions = {".pdf", ".docx", ".doc"}
    files = [f for f in Path(FOLDER).iterdir()
             if f.is_file() and f.suffix.lower() in extensions]
    files.sort(key=lambda f: f.name)

    logger.info(f"Processing {len(files)} documents with docling parser")
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    results = []
    for i, file_path in enumerate(files, 1):
        logger.info(f"[{i}/{len(files)}] {file_path.name}")
        doc_output = str(Path(OUTPUT_DIR) / file_path.stem)

        try:
            await rag.process_document_complete(
                file_path=str(file_path),
                output_dir=doc_output,
                parse_method="auto",
            )
            logger.info(f"  OK: {file_path.name}")
            results.append({"file": file_path.name, "status": "success"})
        except Exception as e:
            logger.error(f"  FAILED: {file_path.name}: {e}")
            results.append({"file": file_path.name, "status": "failed", "error": str(e)})

    # Summary
    succeeded = sum(1 for r in results if r["status"] == "success")
    failed = [r for r in results if r["status"] == "failed"]

    logger.info(f"\nDone: {succeeded}/{len(files)} succeeded")
    if failed:
        logger.warning(f"Failed ({len(failed)}):")
        for r in failed:
            logger.warning(f"  - {r['file']}: {r['error'][:80]}")

    # Save results
    results_path = Path(OUTPUT_DIR) / "retry_results.json"
    results_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    logger.info(f"Results saved to {results_path}")
    logger.info("WebUI: http://localhost:9621")

    await lightrag_instance.finalize_storages()


if __name__ == "__main__":
    configure_logging()
    print("PWS Retry Ingestion (docling parser)")
    print("=" * 45)
    asyncio.run(run())

