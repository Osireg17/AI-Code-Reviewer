"""Index coding convention documents into Pinecone vector database."""

import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_openai import OpenAIEmbeddings
from langchain_pinecone import PineconeVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pinecone import Pinecone

# Load environment variables from .env.local
env_path = Path(__file__).parent.parent / ".env.local"
load_dotenv(env_path)

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))


def load_documents_config(config_path: Path) -> list[dict]:
    """Load documents configuration from YAML file."""
    with open(config_path) as f:
        return yaml.safe_load(f)


def load_document(file_path: Path) -> list:
    """Load a document using appropriate loader based on file type."""
    if file_path.suffix.lower() == ".pdf":
        loader = PyPDFLoader(str(file_path))
    elif file_path.suffix.lower() in [".md", ".txt"]:
        loader = TextLoader(str(file_path))
    else:
        raise ValueError(f"Unsupported file type: {file_path.suffix}")

    return loader.load()


def chunk_documents(
    documents: list, chunk_size: int = 1000, chunk_overlap: int = 200
) -> list:
    """Split documents into chunks for embedding."""
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    return text_splitter.split_documents(documents)


def _load_indexing_config() -> tuple[str, str, str, Path, Path] | None:
    """Validate environment and return indexing configuration."""
    api_key = os.getenv("PINECONE_API_KEY")
    openai_key = os.getenv("OPENAI_API_KEY")
    index_name = os.getenv("PINECONE_INDEX_NAME", "code-style-guides")

    if not api_key:
        print(" Error: PINECONE_API_KEY not found in environment")
        return None

    if not openai_key:
        print(" Error: OPENAI_API_KEY not found in environment")
        return None

    project_root = Path(__file__).parent.parent
    config_path = project_root / "Coding Conventions" / "documents.yaml"
    docs_base_path = project_root / "Coding Conventions"

    if not config_path.exists():
        print(f" Error: Configuration file not found: {config_path}")
        return None

    return api_key, openai_key, index_name, config_path, docs_base_path


def _initialize_index(api_key: str, index_name: str) -> object | None:
    """Connect to Pinecone and verify the configured index exists."""
    print("Initializing Pinecone client...")
    pc = Pinecone(api_key=api_key)

    existing_indexes = [idx.name for idx in pc.list_indexes().indexes]
    if index_name not in existing_indexes:
        print(f" Error: Index '{index_name}' does not exist")
        print(f"   Available indexes: {existing_indexes}")
        print("   Run 'python scripts/setup_pinecone.py' first")
        return None

    index = pc.Index(index_name)
    print(f" Connected to index: {index_name}")
    print()
    return index


def _initialize_embeddings(openai_key: str) -> OpenAIEmbeddings:
    """Initialize the embedding model used for document vectors."""
    print("Initializing OpenAI embeddings...")
    embeddings = OpenAIEmbeddings(
        model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
        openai_api_key=openai_key,  # type: ignore
    )
    print(" Embeddings initialized")
    print()
    return embeddings


def _add_document_metadata(documents: list, doc_config: dict, file_path: Path) -> None:
    """Add configured metadata to every loaded document page."""
    metadata = {
        "language": doc_config["language"],
        "namespace": doc_config["namespace"],
        "source": doc_config["source"],
        "document_type": doc_config.get("document_type", "unknown"),
        "file_name": file_path.name,
    }
    if doc_config.get("url"):
        metadata["url"] = doc_config["url"]

    for doc in documents:
        doc.metadata.update(metadata)


def _process_document(
    doc_config: dict, docs_base_path: Path, index: object, embeddings: OpenAIEmbeddings
) -> int:
    """Load, chunk, and upload one configured document."""
    file_path = docs_base_path / doc_config["file_path"]
    namespace = doc_config["namespace"]

    print("   Loading document...")
    documents = load_document(file_path)
    print(f"   Loaded {len(documents)} pages")

    _add_document_metadata(documents, doc_config, file_path)

    print("   Chunking document...")
    chunks = chunk_documents(documents)
    print(f"   Created {len(chunks)} chunks")

    print(f"   Uploading to Pinecone (namespace: {namespace})...")
    vector_store = PineconeVectorStore(
        index=index,
        embedding=embeddings,
        namespace=namespace,
    )

    batch_size = 50
    batch_count = (len(chunks) + batch_size - 1) // batch_size
    for j in range(0, len(chunks), batch_size):
        vector_store.add_documents(chunks[j : j + batch_size])
        print(f"   Uploaded batch {j // batch_size + 1}/{batch_count}")

    return len(chunks)


def _print_index_stats(index) -> None:
    """Print statistics for the Pinecone index."""
    print("Checking index statistics...")
    stats = index.describe_index_stats()
    print(f"   Total vectors: {stats.total_vector_count}")
    print(f"   Namespaces: {list(stats.namespaces.keys())}")
    for ns, ns_stats in stats.namespaces.items():
        print(f"      - {ns}: {ns_stats.vector_count} vectors")
    print()


def index_documents() -> bool:
    """Index all documents from configuration into Pinecone."""
    config = _load_indexing_config()
    if config is None:
        return False

    api_key, openai_key, index_name, config_path, docs_base_path = config

    _extracted_from_index_documents_25("Document Indexing for RAG Knowledge Base")
    print()

    index = _initialize_index(api_key, index_name)
    if index is None:
        return False

    embeddings = _initialize_embeddings(openai_key)

    print("Loading document configuration...")
    doc_configs = load_documents_config(config_path)
    print(f" Found {len(doc_configs)} documents to index")
    print()

    # Process each document
    total_chunks = 0
    processed_docs = 0
    failed_docs = []

    for i, doc_config in enumerate(doc_configs, 1):
        file_path = docs_base_path / doc_config["file_path"]
        namespace = doc_config["namespace"]
        language = doc_config["language"]
        source = doc_config["source"]

        print(f"[{i}/{len(doc_configs)}] Processing: {file_path.name}")
        print(f"   Language: {language} | Namespace: {namespace} | Source: {source}")

        if not file_path.exists():
            print("   Warning: File not found, skipping")
            failed_docs.append((str(file_path), "File not found"))
            print()
            continue

        try:
            chunks_indexed = _process_document(
                doc_config, docs_base_path, index, embeddings
            )
            total_chunks += chunks_indexed
            processed_docs += 1
            print(f"   Successfully indexed {chunks_indexed} chunks")

        except Exception as e:
            print(f"   Error processing document: {e}")
            failed_docs.append((str(file_path), str(e)))

        print()

    _extracted_from_index_documents_25("Indexing Summary")
    print(f" Successfully processed: {processed_docs}/{len(doc_configs)} documents")
    print(f" Total chunks indexed: {total_chunks}")
    print(f" Index name: {index_name}")
    print()

    if failed_docs:
        print(" Failed documents:")
        for file_path, error in failed_docs:
            print(f"   - {file_path}: {error}")
        print()

    _print_index_stats(index)

    print(" Indexing complete!")
    return True


# TODO Rename this here and in `index_documents`
def _extracted_from_index_documents_25(arg0: str) -> None:
    print("=" * 70)
    print(arg0)
    print("=" * 70)


if __name__ == "__main__":
    success = index_documents()
    sys.exit(0 if success else 1)
