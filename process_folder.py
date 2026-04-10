#!/usr/bin/env python
"""
Batch ingest a folder of PWS documents into the LightRAG knowledge graph
using RAGAnything's multimodal pipeline, with per-document metadata extraction.

Usage:
    .venv-mineru\\Scripts\\activate
    python process_folder.py
"""

import os
import json
import asyncio
import argparse
import logging
import logging.config
from pathlib import Path
from datetime import datetime

import sys

# Add venv Scripts to PATH so the 'mineru' CLI command is found by RAGAnything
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

# ─── Domain context injected into every LLM extraction call ──────────────────
DOMAIN_SYSTEM_PROMPT = """You are an expert analyst extracting entities and relationships
from U.S. Government contract Performance Work Statements (PWS).

Domain context:
- These documents are PWS contracts won or pursued by AccelGov, a Joint Venture (JV)
  between 22nd Century Technologies (22CANS) and AGovX.
- Key entities to recognize: government agencies (Army, DHA, DISA, DFC, DHS, FEMA, DLA,
  DOI, IRS, NARA, NAWCAD, NCCIH, Treasury, USACE, USDA, USMC), contract vehicles,
  task orders, PWS sections, deliverables, labor categories, and performance metrics.
- AccelGov / 22CANS / AGovX are the contractor/JV entities across these documents.
- Extract relationships between agencies, contract requirements, labor categories,
  deliverables, and compliance standards (NIST, CMMC, FedRAMP, etc.).
"""

METADATA_EXTRACTION_PROMPT = """Extract structured metadata from this government PWS document excerpt.
Return ONLY a valid JSON object with exactly these fields (use null if not found):

{{
  "agency": "Full name of the government agency (e.g. Defense Health Agency)",
  "agency_abbreviation": "Abbreviation (e.g. DHA)",
  "contract_name": "Official name or title of the contract/program",
  "contract_number": "Contract or solicitation number if present",
  "date": "Date of the PWS document (YYYY-MM-DD or best approximation)",
  "period_of_performance": "Performance period (e.g. 1 base year + 4 option years)",
  "place_of_performance": "Location(s) where work is performed",
  "scope": "2-3 sentence summary of what services are required",
  "contract_type": "Contract type (e.g. IDIQ, BPA, FFP, T&M, CPFF)",
  "naics_code": "NAICS code if mentioned",
  "set_aside": "Small business set-aside type if mentioned (e.g. 8(a), SDVOSB, WOSB)",
  "key_requirements": ["list", "of", "3-5", "main", "requirements"],
  "compliance_standards": ["NIST", "CMMC", "FedRAMP", "etc. if mentioned"],
  "contractor": "AccelGov / 22CANS / AGovX or null if not specified",
  "source_file": "{filename}"
}}

Document excerpt:
{text}"""


def configure_logging():
    log_dir = os.getenv("LOG_DIR", os.getcwd())
    log_file_path = os.path.abspath(os.path.join(log_dir, "process_folder.log"))
    print(f"\nLog file: {log_file_path}\n")
    os.makedirs(log_dir, exist_ok=True)

    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {"format": "%(levelname)s: %(message)s"},
            "detailed": {"format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s"},
        },
        "handlers": {
            "console": {
                "formatter": "default",
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stderr",
            },
            "file": {
                "formatter": "detailed",
                "class": "logging.handlers.RotatingFileHandler",
                "filename": log_file_path,
                "maxBytes": int(os.getenv("LOG_MAX_BYTES", 10485760)),
                "backupCount": int(os.getenv("LOG_BACKUP_COUNT", 5)),
                "encoding": "utf-8",
            },
        },
        "loggers": {
            "lightrag": {"handlers": ["console", "file"], "level": "INFO", "propagate": False},
        },
    })
    logger.setLevel(logging.INFO)
    set_verbose_debug(os.getenv("VERBOSE", "false").lower() == "true")


async def extract_metadata(filename: str, text_excerpt: str, api_key: str,
                            base_url: str) -> dict:
    """Run structured metadata extraction on the first ~3000 chars of parsed text."""
    prompt = METADATA_EXTRACTION_PROMPT.format(
        filename=filename,
        text=text_excerpt[:3000]
    )
    try:
        raw = await openai_complete_if_cache(
            "gpt-4.1-mini",
            prompt,
            system_prompt="You are a precise metadata extractor. Return only valid JSON.",
            history_messages=[],
            api_key=api_key,
            base_url=base_url,
        )
        # Strip markdown code fences if present
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        return json.loads(raw.strip())
    except Exception as e:
        logger.warning(f"Metadata extraction failed for {filename}: {e}")
        return {"source_file": filename, "error": str(e)}


def metadata_to_text(meta: dict) -> str:
    """Convert metadata dict to a natural language string for graph insertion."""
    lines = [f"DOCUMENT METADATA: {meta.get('source_file', 'unknown')}"]
    if meta.get("agency"):
        lines.append(f"Agency: {meta['agency']} ({meta.get('agency_abbreviation', '')})")
    if meta.get("contract_name"):
        lines.append(f"Contract Name: {meta['contract_name']}")
    if meta.get("contract_number"):
        lines.append(f"Contract Number: {meta['contract_number']}")
    if meta.get("date"):
        lines.append(f"Date: {meta['date']}")
    if meta.get("period_of_performance"):
        lines.append(f"Period of Performance: {meta['period_of_performance']}")
    if meta.get("place_of_performance"):
        lines.append(f"Place of Performance: {meta['place_of_performance']}")
    if meta.get("scope"):
        lines.append(f"Scope: {meta['scope']}")
    if meta.get("contract_type"):
        lines.append(f"Contract Type: {meta['contract_type']}")
    if meta.get("set_aside"):
        lines.append(f"Set-Aside: {meta['set_aside']}")
    if meta.get("key_requirements"):
        lines.append(f"Key Requirements: {'; '.join(meta['key_requirements'])}")
    if meta.get("compliance_standards"):
        lines.append(f"Compliance Standards: {', '.join(meta['compliance_standards'])}")
    if meta.get("contractor"):
        lines.append(f"Contractor: {meta['contractor']}")
    return "\n".join(lines)


async def ingest_folder(folder_path: str, output_dir: str, working_dir: str,
                         api_key: str, base_url: str, parser: str):

    config = RAGAnythingConfig(
        working_dir=working_dir,
        parser=parser,
        parse_method="auto",
        enable_image_processing=True,
        enable_table_processing=True,
        enable_equation_processing=True,
    )

    def llm_model_func(prompt, system_prompt=None, history_messages=[], **kwargs):
        combined_system = DOMAIN_SYSTEM_PROMPT
        if system_prompt:
            combined_system = combined_system + "\n\n" + system_prompt
        return openai_complete_if_cache(
            "gpt-4.1-mini",
            prompt,
            system_prompt=combined_system,
            history_messages=history_messages,
            api_key=api_key,
            base_url=base_url,
            **kwargs,
        )

    def vision_model_func(prompt, system_prompt=None, history_messages=[],
                           image_data=None, messages=None, **kwargs):
        if messages:
            return openai_complete_if_cache(
                "gpt-4.1-mini", "",
                system_prompt=None, history_messages=[],
                messages=messages, api_key=api_key, base_url=base_url, **kwargs,
            )
        elif image_data:
            return openai_complete_if_cache(
                "gpt-4.1-mini", "",
                system_prompt=None, history_messages=[],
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
            api_key=api_key,
            base_url=base_url,
        ),
    )

    # Create and initialize LightRAG directly so we can access it immediately
    lightrag_instance = LightRAG(
        working_dir=working_dir,
        llm_model_func=llm_model_func,
        embedding_func=embedding_func,
        enable_llm_cache=True,
        enable_llm_cache_for_entity_extract=True,
    )
    await lightrag_instance.initialize_storages()

    rag = RAGAnything(
        config=config,
        lightrag=lightrag_instance,
        llm_model_func=llm_model_func,
        vision_model_func=vision_model_func,
        embedding_func=embedding_func,
    )

    # Insert JV domain metadata once to seed the graph
    logger.info("Inserting AccelGov domain context...")
    await lightrag_instance.ainsert(
        "AccelGov is a Joint Venture (JV) between 22nd Century Technologies (22CANS) and AGovX. "
        "AccelGov pursues and wins U.S. Federal Government contracts across agencies including "
        "Army, DHA, DISA, DFC, DHS, FEMA, DLA, DOI, IRS, NARA, NAWCAD, NCCIH, Treasury, "
        "USACE, USDA, and USMC. The documents in this knowledge base are Performance Work "
        "Statements (PWS) from these government contracts."
    )

    # Collect all supported files
    extensions = {".pdf", ".docx", ".doc"}
    files = [
        f for f in Path(folder_path).iterdir()
        if f.is_file() and f.suffix.lower() in extensions
    ]
    logger.info(f"Found {len(files)} documents to process in {folder_path}")

    all_metadata = []
    metadata_dir = Path(output_dir) / "metadata"
    metadata_dir.mkdir(parents=True, exist_ok=True)

    for i, file_path in enumerate(files, 1):
        logger.info(f"[{i}/{len(files)}] Processing: {file_path.name}")
        doc_output_dir = str(Path(output_dir) / file_path.stem)

        # Use docling for DOCX (no LibreOffice needed), mineru for PDFs
        doc_parser = "docling" if file_path.suffix.lower() in {".docx", ".doc"} else parser

        try:
            # 1. Parse and ingest the document
            rag.config.parser = doc_parser
            await rag.process_document_complete(
                file_path=str(file_path),
                output_dir=doc_output_dir,
                parse_method="auto",
            )

            # 2. Read parsed markdown for metadata extraction
            #    MinerU writes {stem}.md in the output dir
            parsed_md = Path(doc_output_dir) / f"{file_path.stem}.md"
            text_excerpt = ""
            if parsed_md.exists():
                text_excerpt = parsed_md.read_text(encoding="utf-8", errors="ignore")
            else:
                # Fallback: search for any .md file in output
                md_files = list(Path(doc_output_dir).glob("**/*.md"))
                if md_files:
                    text_excerpt = md_files[0].read_text(encoding="utf-8", errors="ignore")

            # 3. Extract structured metadata
            logger.info(f"  Extracting metadata for {file_path.name}...")
            meta = await extract_metadata(file_path.name, text_excerpt, api_key, base_url)
            meta["processed_at"] = datetime.now().isoformat()
            meta["source_file"] = file_path.name

            # 4. Save individual JSON sidecar
            sidecar_path = metadata_dir / f"{file_path.stem}.meta.json"
            sidecar_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
            logger.info(f"  Metadata saved → {sidecar_path.name}")

            # 5. Insert metadata as a graph node
            await lightrag_instance.ainsert(
                metadata_to_text(meta),
                file_paths=[str(file_path)],
            )

            all_metadata.append(meta)

        except Exception as e:
            logger.error(f"  Failed to process {file_path.name}: {e}")
            all_metadata.append({"source_file": file_path.name, "error": str(e)})

    # Save consolidated metadata index
    index_path = Path(output_dir) / "metadata_index.json"
    index_path.write_text(json.dumps(all_metadata, indent=2), encoding="utf-8")
    logger.info(f"\n✅ Done. {len(files)} documents processed.")
    logger.info(f"   Metadata index → {index_path}")
    logger.info(f"   WebUI          → http://localhost:9621")


def main():
    parser = argparse.ArgumentParser(description="Batch ingest PWS documents with metadata extraction")
    parser.add_argument("--folder", "-f",
        default=r"C:\Users\tssan\Downloads\General\General\PWS\JV",
        help="Folder containing PWS documents")
    parser.add_argument("--working_dir", "-w", default="./data/rag_storage")
    parser.add_argument("--output", "-o", default="./output/pws_jv")
    parser.add_argument("--api-key", default=os.getenv("LLM_BINDING_API_KEY"))
    parser.add_argument("--base-url", default=os.getenv("LLM_BINDING_HOST"))
    parser.add_argument("--parser", default=os.getenv("PARSER", "mineru"))
    args = parser.parse_args()

    if not args.api_key:
        logger.error("OpenAI API key required — set LLM_BINDING_API_KEY or use --api-key")
        return

    os.makedirs(args.output, exist_ok=True)
    asyncio.run(ingest_folder(
        folder_path=args.folder,
        output_dir=args.output,
        working_dir=args.working_dir,
        api_key=args.api_key,
        base_url=args.base_url,
        parser=args.parser,
    ))


if __name__ == "__main__":
    configure_logging()
    print("AccelGov PWS Folder Ingestion + Metadata Extraction")
    print("=" * 50)
    print(f"Source : C:\\Users\\tssan\\Downloads\\General\\General\\PWS\\JV")
    print(f"Target : ./data/rag_storage -> http://localhost:9621")
    print(f"Output : ./output/pws_jv/metadata/")
    print("=" * 50)
    main()
