"""Unit tests for the CodebaseIndexService."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.services.codebase_index_service import (
    CodebaseIndexService,
)

# ==========================================
# 1. INITIALIZATION & AVAILABILITY TESTS
# ==========================================


@patch("src.services.codebase_index_service.settings")
def test_init_no_pinecone_api_key(mock_settings):
    """Test service initialization when Pinecone API key is missing."""
    mock_settings.pinecone_api_key = None
    service = CodebaseIndexService()
    assert not service.is_available()
    assert service.pc is None
    assert service.index is None
    assert service.embeddings is None


@patch("src.services.codebase_index_service.settings")
@patch("src.services.codebase_index_service.Pinecone")
def test_init_index_not_exists(mock_pinecone, mock_settings):
    """Test service initialization when the specified index does not exist in Pinecone."""
    mock_settings.pinecone_api_key = "test-api-key"  # pragma: allowlist secret
    mock_settings.pinecone_index_name = "target-index"

    mock_pc = MagicMock()
    mock_pinecone.return_value = mock_pc

    # Mock Pinecone list_indexes returning other index names
    mock_index_info = MagicMock()
    mock_index_info.name = "other-index"
    mock_pc.list_indexes.return_value.indexes = [mock_index_info]

    service = CodebaseIndexService()
    assert not service.is_available()
    assert service.pc is None
    assert service.index is None
    assert service.embeddings is None


@patch("src.services.codebase_index_service.settings")
@patch("src.services.codebase_index_service.Pinecone")
def test_init_exception_raised(mock_pinecone, mock_settings):
    """Test initialization when an exception is raised by the Pinecone client."""
    mock_settings.pinecone_api_key = "test-api-key"  # pragma: allowlist secret
    mock_pinecone.side_effect = Exception("Connection error")

    service = CodebaseIndexService()
    assert not service.is_available()
    assert service.pc is None
    assert service.index is None
    assert service.embeddings is None


def test_is_available():
    """Test is_available returns True only when all components are initialized."""
    service = CodebaseIndexService()

    # Force unavailable state
    service.pc = None
    assert not service.is_available()

    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()
    assert service.is_available()


# ==========================================
# 2. LANGUAGE DETECTION TESTS
# ==========================================


@pytest.mark.parametrize(
    "file_path,expected_language",
    [
        ("test.py", "python"),
        ("path/to/script.js", "javascript"),
        ("component.jsx", "javascript"),
        ("src/types.ts", "typescript"),
        ("app.tsx", "typescript"),
        ("main.go", "go"),
        ("Service.java", "java"),
        ("styles.css", None),
        ("README.md", None),
        ("config.json", None),
    ],
)
def test_detect_language(file_path, expected_language):
    """Test language detection based on file extensions."""
    service = CodebaseIndexService()
    assert service._detect_language(file_path) == expected_language


# ==========================================
# 3. AST PARSING TESTS
# ==========================================


def test_parse_functions_python():
    """Test parsing of python function definitions using tree-sitter."""
    service = CodebaseIndexService()
    code = """
def hello_world(name: str) -> None:
    print(f"Hello, {name}!")
    another_call()

class Helper:
    def helper_method(self):
        self.do_something()
"""
    results = service._parse_functions(code, "python")
    assert len(results) == 2

    # 1. Test hello_world
    assert results[0]["name"] == "hello_world"
    assert results[0]["signature"] == "hello_world(name: str) -> None"
    assert "print" in results[0]["calls"]
    assert "another_call" in results[0]["calls"]

    # 2. Test helper_method
    assert results[1]["name"] == "helper_method"
    assert results[1]["signature"] == "helper_method(self)"
    assert "do_something" in results[1]["calls"]


def test_parse_functions_unsupported_language_raises_error():
    """Test that parsing functions in an unsupported language raises a ValueError."""
    service = CodebaseIndexService()
    with pytest.raises(ValueError, match="Unrecognized language: unsupported"):
        service._parse_functions("def test(): pass", "unsupported")


@patch("src.services.codebase_index_service.get_language")
def test_parse_functions_load_language_error(mock_get_language):
    """Test that _parse_functions raises ValueError when tree-sitter language load fails."""
    mock_get_language.side_effect = Exception("Load failure")
    service = CodebaseIndexService()
    with pytest.raises(
        ValueError, match="Failed to load language python: Load failure"
    ):
        service._parse_functions("def test(): pass", "python")


# ==========================================
# 4. EMBEDDING & UPSERT TESTS
# ==========================================


@pytest.mark.asyncio
@patch("src.services.codebase_index_service.settings")
async def test_embed_and_upsert_raises_when_clients_none(mock_settings):
    """Test _embed_and_upsert raises RuntimeError when index or embeddings clients are None."""
    mock_settings.pinecone_api_key = None
    service = CodebaseIndexService()
    with pytest.raises(
        RuntimeError, match="Codebase index service components are not initialized"
    ):
        await service._embed_and_upsert([{"name": "test"}], "namespace", "file.py")


@pytest.mark.asyncio
async def test_embed_and_upsert_empty_chunks():
    """Test that embed_and_upsert does nothing and returns if chunks list is empty."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    await service._embed_and_upsert([], "namespace", "file.py")
    service.index.upsert.assert_not_called()


@pytest.mark.asyncio
@patch("src.services.codebase_index_service._PINECONE_UPSERT_BATCH_SIZE", 2)
async def test_embed_and_upsert_success_with_batching():
    """Test successful embedding and upserting with batching logic."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    # Mock asynchronous embeddings generator
    service.embeddings.aembed_documents = AsyncMock(
        return_value=[[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]
    )

    chunks = [
        {"name": "func_one", "signature": "def func_one()", "calls": ["call_a"]},
        {"name": "func_two", "signature": "def func_two()", "calls": ["call_b"]},
        {"name": "func_three", "signature": "def func_three()", "calls": []},
    ]

    await service._embed_and_upsert(chunks, "test_owner__test_repo", "src/main.py")

    # Verify embeddings were requested for all texts
    expected_texts = [
        "def func_one()\ncalls: call_a",
        "def func_two()\ncalls: call_b",
        "def func_three()\ncalls: ",
    ]
    service.embeddings.aembed_documents.assert_called_once_with(expected_texts)

    # Since batch size is patched to 2, upsert should be called twice:
    # Batch 1 (size 2), Batch 2 (size 1)
    assert service.index.upsert.call_count == 2

    # Verify first batch parameters
    call_args_1 = service.index.upsert.call_args_list[0]
    kwargs_1 = call_args_1.kwargs
    assert kwargs_1["namespace"] == "test_owner__test_repo"
    assert len(kwargs_1["vectors"]) == 2
    assert kwargs_1["vectors"][0] == (
        "test_owner__test_repo:src/main.py:func_one",
        [0.1, 0.2],
        {
            "file_path": "src/main.py",
            "function_name": "func_one",
            "calls": ["call_a"],
            "language": "python",
            "text": "def func_one()\ncalls: call_a",
            "kind": "function",
        },
    )

    # Verify second batch parameters
    call_args_2 = service.index.upsert.call_args_list[1]
    kwargs_2 = call_args_2.kwargs
    assert kwargs_2["namespace"] == "test_owner__test_repo"
    assert len(kwargs_2["vectors"]) == 1
    assert kwargs_2["vectors"][0] == (
        "test_owner__test_repo:src/main.py:func_three",
        [0.5, 0.6],
        {
            "file_path": "src/main.py",
            "function_name": "func_three",
            "calls": [],
            "language": "python",
            "text": "def func_three()\ncalls: ",
            "kind": "function",
        },
    )


# ==========================================
# 5. INDEX CHANGED FILES TESTS
# ==========================================


@pytest.mark.asyncio
async def test_index_changed_files_service_unavailable():
    """Test index_changed_files raises RuntimeError if service is not available."""
    service = CodebaseIndexService()
    repo = MagicMock()
    pr = MagicMock()
    with (
        patch.object(service, "is_available", return_value=False),
        pytest.raises(RuntimeError, match="Codebase index service is not available"),
    ):
        await service.index_changed_files(repo, pr)


@pytest.mark.asyncio
async def test_index_changed_files_pr_error():
    """Test that index_changed_files raises RuntimeError if get_files fails."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    pr = MagicMock()
    pr.get_files.side_effect = Exception("GitHub API rate limit")

    # Setup owner and repo information
    pr.base.repo.owner.login = "owner"
    pr.base.repo.name = "repo"

    repo = MagicMock()

    with pytest.raises(RuntimeError, match="Failed to get changed files from PR"):
        await service.index_changed_files(repo, pr)


@pytest.mark.asyncio
async def test_index_changed_files_success_flow():
    """Test the complete successful flow of index_changed_files including skipping."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    # Mock PR file list:
    # 1. Removed file (should be skipped)
    # 2. Unsupported file (should be skipped)
    # 3. Supported python file with functions (should be indexed)
    # 4. Supported python file with no functions (indexed as one whole-file vector)
    # 5. Markdown file (indexed as one whole-file vector)

    file_removed = MagicMock()
    file_removed.filename = "old.py"
    file_removed.status = "removed"

    file_unsupported = MagicMock()
    file_unsupported.filename = "styles.css"
    file_unsupported.status = "modified"

    file_doc = MagicMock()
    file_doc.filename = "doc.md"
    file_doc.status = "modified"

    file_valid = MagicMock()
    file_valid.filename = "main.py"
    file_valid.status = "modified"

    file_empty = MagicMock()
    file_empty.filename = "empty.py"
    file_empty.status = "added"

    pr = MagicMock()
    pr.get_files.return_value = [
        file_removed,
        file_unsupported,
        file_valid,
        file_empty,
        file_doc,
    ]
    pr.base.repo.owner.login = "Owner"
    pr.base.repo.name = "Repo"
    pr.head.sha = "commitsha123"

    # Mock repo.get_contents
    repo = MagicMock()
    github_file_valid = MagicMock()
    github_file_valid.decoded_content = b"def run():\n    pass"

    github_file_empty = MagicMock()
    github_file_empty.decoded_content = b"# Just comments"

    github_file_doc = MagicMock()
    github_file_doc.decoded_content = b"# Title\n\nSome docs"

    def get_contents_side_effect(filename, ref):
        if filename == "main.py":
            return github_file_valid
        if filename == "empty.py":
            return github_file_empty
        if filename == "doc.md":
            return github_file_doc
        return None

    repo.get_contents.side_effect = get_contents_side_effect

    # Mock AST parser and embed/upsert
    with (
        patch.object(service, "_parse_functions") as mock_parse,
        patch.object(
            service, "_embed_and_upsert", new_callable=AsyncMock
        ) as mock_embed,
    ):
        mock_parse.side_effect = lambda content, lang: (
            [{"name": "run", "signature": "def run()", "calls": []}]
            if content == "def run():\n    pass"
            else []
        )

        result = await service.index_changed_files(repo, pr)

        # Assertions on indexing results
        assert result.files_indexed == 3
        assert len(result.files_skipped) == 2

        # Verify skipped reasons
        assert result.files_skipped[0] == {
            "file": "old.py",
            "reason": "file removed — vectors deleted",
        }
        assert result.files_skipped[1] == {
            "file": "styles.css",
            "reason": "unsupported language",
        }

        # Function chunks for main.py; whole-file chunks for empty.py and doc.md
        embedded = {c.args[2]: c.args[0] for c in mock_embed.call_args_list}
        assert set(embedded) == {"main.py", "empty.py", "doc.md"}
        assert embedded["main.py"] == [
            {"name": "run", "signature": "def run()", "calls": []}
        ]
        for path in ("empty.py", "doc.md"):
            assert len(embedded[path]) == 1
            assert embedded[path][0]["kind"] == "file"
            assert embedded[path][0]["signature"].startswith(f"file: {path}")


@pytest.mark.asyncio
async def test_index_changed_files_fetch_failure_raises():
    """Test that failure to fetch file content raises RuntimeError and stops indexing."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    file_valid = MagicMock()
    file_valid.filename = "main.py"
    file_valid.status = "modified"

    pr = MagicMock()
    pr.get_files.return_value = [file_valid]
    pr.base.repo.owner.login = "owner"
    pr.base.repo.name = "repo"
    pr.head.sha = "sha"

    repo = MagicMock()
    repo.get_contents.side_effect = Exception("GitHub API error")

    with pytest.raises(RuntimeError, match="Failed to fetch content for file main.py"):
        await service.index_changed_files(repo, pr)


@pytest.mark.asyncio
async def test_index_changed_files_parse_error_skips():
    """Test that a parser error in one file skips it but doesn't crash the service."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    file_fail = MagicMock()
    file_fail.filename = "bad.py"
    file_fail.status = "modified"

    file_ok = MagicMock()
    file_ok.filename = "good.py"
    file_ok.status = "modified"

    pr = MagicMock()
    pr.get_files.return_value = [file_fail, file_ok]
    pr.base.repo.owner.login = "owner"
    pr.base.repo.name = "repo"
    pr.head.sha = "sha"

    repo = MagicMock()
    github_file = MagicMock()
    github_file.decoded_content = b"content"
    repo.get_contents.return_value = github_file

    with (
        patch.object(service, "_parse_functions") as mock_parse,
        patch.object(
            service, "_embed_and_upsert", new_callable=AsyncMock
        ) as mock_embed,
    ):
        # First file raises error, second file returns function
        mock_parse.side_effect = [
            Exception("Syntax error"),
            [{"name": "foo", "signature": "def foo()", "calls": []}],
        ]

        result = await service.index_changed_files(repo, pr)

        assert result.files_indexed == 1
        assert len(result.files_skipped) == 1
        assert result.files_skipped[0] == {
            "file": "bad.py",
            "reason": "parse error: Syntax error",
        }

        # Verify only the second file was embedded
        mock_embed.assert_called_once_with(
            [{"name": "foo", "signature": "def foo()", "calls": []}],
            "owner__repo",
            "good.py",
        )


@pytest.mark.asyncio
async def test_index_changed_files_embed_failure_raises():
    """Test that embedding/upsert error raises RuntimeError and stops indexing."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    file_valid = MagicMock()
    file_valid.filename = "main.py"
    file_valid.status = "modified"

    pr = MagicMock()
    pr.get_files.return_value = [file_valid]
    pr.base.repo.owner.login = "owner"
    pr.base.repo.name = "repo"
    pr.head.sha = "sha"

    repo = MagicMock()
    github_file = MagicMock()
    github_file.decoded_content = b"def run():\n    pass"
    repo.get_contents.return_value = github_file

    with (
        patch.object(service, "_parse_functions") as mock_parse,
        patch.object(
            service, "_embed_and_upsert", new_callable=AsyncMock
        ) as mock_embed,
    ):
        mock_parse.return_value = [
            {"name": "run", "signature": "def run()", "calls": []}
        ]
        mock_embed.side_effect = Exception("Pinecone write timeout")

        with pytest.raises(
            RuntimeError,
            match="Failed to embed and upsert file main.py to codebase index",
        ):
            await service.index_changed_files(repo, pr)


@pytest.mark.asyncio
@patch("src.services.codebase_index_service.CodebaseIndexService.is_available")
async def test_search_codebase_success_semantic(mock_is_available):
    """Test successful codebase search in semantic mode via service."""
    mock_is_available.return_value = True
    service = CodebaseIndexService()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    service.embeddings.aembed_query = AsyncMock(return_value=[0.1] * 1536)

    mock_match = MagicMock()
    mock_match.score = 0.85
    mock_match.metadata = {
        "file_path": "src/main.py",
        "function_name": "my_func",
        "calls": [],
        "language": "python",
        "text": "def my_func():\ncalls: ",
    }

    mock_response = MagicMock()
    mock_response.matches = [mock_match]
    service.index.query.return_value = mock_response

    results = await service.search_codebase(
        query="test",
        namespace="owner__repo",
        mode="semantic",
        language="python",
        top_k=3,
    )

    assert len(results) == 1
    assert results[0]["function_name"] == "my_func"
    assert results[0]["file_path"] == "src/main.py"
    assert results[0]["signature"] == "def my_func():"
    assert results[0]["calls"] == []
    assert results[0]["score"] == 0.85

    service.embeddings.aembed_query.assert_called_once_with("test")
    service.index.query.assert_called_once_with(
        vector=[0.1] * 1536,
        filter={"language": "python"},
        top_k=3,
        namespace="owner__repo",
        include_metadata=True,
    )


@pytest.mark.asyncio
@patch("src.services.codebase_index_service.CodebaseIndexService.is_available")
async def test_search_codebase_success_exact_call(mock_is_available):
    """Test successful codebase search in exact_call mode via service."""
    mock_is_available.return_value = True
    service = CodebaseIndexService()
    service.index = MagicMock()

    mock_match = MagicMock()
    mock_match.score = 0.95
    mock_match.metadata = {
        "file_path": "src/handlers/checkout.py",
        "function_name": "checkout",
        "calls": ["process_payment", "send_receipt"],
        "language": "python",
        "text": "async def checkout(cart: Cart) -> Order\ncalls: process_payment, send_receipt",
    }

    mock_response = MagicMock()
    mock_response.matches = [mock_match]
    service.index.query.return_value = mock_response

    results = await service.search_codebase(
        query="process_payment",
        namespace="owner__repo",
        mode="exact_call",
        top_k=5,
    )

    assert len(results) == 1
    assert results[0]["function_name"] == "checkout"
    assert results[0]["file_path"] == "src/handlers/checkout.py"
    assert results[0]["signature"] == "async def checkout(cart: Cart) -> Order"
    assert results[0]["calls"] == ["process_payment", "send_receipt"]
    assert results[0]["score"] == 0.95

    service.index.query.assert_called_once_with(
        vector=[0.0] * 1536,
        filter={"calls": {"$in": ["process_payment"]}},
        top_k=5,
        namespace="owner__repo",
        include_metadata=True,
    )


@pytest.mark.asyncio
async def test_search_codebase_service_unavailable():
    """Test search_codebase returns empty list when service is unavailable."""
    service = CodebaseIndexService()
    # Ensure it's unavailable
    service.pc = None

    results = await service.search_codebase(
        query="test",
        namespace="owner__repo",
    )
    assert results == []


@pytest.mark.asyncio
async def test_removed_file_deletes_vectors() -> None:
    """Test that a removed file triggers Pinecone vector deletion."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()
    assert service.is_available()

    repo = MagicMock()
    pr = MagicMock()

    # Mock namespace owner/repo
    pr.base.repo.owner.login = "owner"
    pr.base.repo.name = "repo"

    # Mock files in PR: 1 removed file
    mock_file = MagicMock()
    mock_file.filename = "src/old_file.py"
    mock_file.status = "removed"
    pr.get_files.return_value = [mock_file]

    result = await service.index_changed_files(repo, pr)

    # Assert result includes skip reason
    assert result.files_indexed == 0
    assert len(result.files_skipped) == 1
    assert result.files_skipped[0]["file"] == "src/old_file.py"
    assert "file removed — vectors deleted" in result.files_skipped[0]["reason"]

    # Assert Pinecone delete was called
    service.index.delete.assert_called_once_with(
        filter={"file_path": "src/old_file.py"}, namespace="owner__repo"
    )


@pytest.mark.asyncio
@patch("src.services.codebase_index_service.settings")
async def test_namespace_exists_returns_true_on_200(mock_settings) -> None:
    """Test namespace_exists returns True when httpx response is 200."""
    mock_settings.pinecone_api_key = "test-key"  # pragma: allowlist secret
    mock_settings.pinecone_codebase_index_name = "test-index"

    service = CodebaseIndexService()
    service.pc = MagicMock()
    mock_index_desc = MagicMock()
    mock_index_desc.host = "test-host.pinecone.io"
    service.pc.describe_index.return_value = mock_index_desc
    service.index = MagicMock()
    service.embeddings = MagicMock()

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_client.get.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_client):
        result = await service.namespace_exists("test-namespace")

    assert result is True
    mock_client.get.assert_called_once_with(
        "https://test-host.pinecone.io/namespaces/test-namespace",
        headers={
            "Api-Key": "test-key",  # pragma: allowlist secret
            "X-Pinecone-Api-Version": "2025-04",
        },
        timeout=10.0,
    )


@pytest.mark.asyncio
@patch("src.services.codebase_index_service.settings")
async def test_namespace_exists_returns_false_on_404(mock_settings) -> None:
    """Test namespace_exists returns False when httpx response is 404."""
    mock_settings.pinecone_api_key = "test-key"  # pragma: allowlist secret
    mock_settings.pinecone_codebase_index_name = "test-index"

    service = CodebaseIndexService()
    service.pc = MagicMock()
    mock_index_desc = MagicMock()
    mock_index_desc.host = "test-host.pinecone.io"
    service.pc.describe_index.return_value = mock_index_desc
    service.index = MagicMock()
    service.embeddings = MagicMock()

    mock_client = AsyncMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 404
    mock_client.get.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_client):
        result = await service.namespace_exists("test-namespace")

    assert result is False


@pytest.mark.asyncio
@patch("src.services.codebase_index_service.settings")
async def test_namespace_exists_returns_false_on_exception(
    mock_settings,
) -> None:
    """Test namespace_exists returns False when httpx call raises exception."""
    mock_settings.pinecone_api_key = "test-key"  # pragma: allowlist secret
    mock_settings.pinecone_codebase_index_name = "test-index"

    service = CodebaseIndexService()
    service.pc = MagicMock()
    mock_index_desc = MagicMock()
    mock_index_desc.host = "test-host.pinecone.io"
    service.pc.describe_index.return_value = mock_index_desc
    service.index = MagicMock()
    service.embeddings = MagicMock()

    mock_client = AsyncMock()
    mock_client.get.side_effect = Exception("HTTP error")

    with patch("httpx.AsyncClient", return_value=mock_client):
        result = await service.namespace_exists("test-namespace")

    assert result is False


@pytest.mark.asyncio
@patch("src.services.codebase_index_service.settings")
async def test_index_full_repo_indexes_supported_files(mock_settings) -> None:
    """Test index_full_repo indexes supported files and skips unsupported ones."""
    mock_settings.pinecone_codebase_index_name = "test-index"

    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()

    mock_embeddings = AsyncMock()
    mock_embeddings.aembed_documents.return_value = [[0.1] * 1536, [0.2] * 1536]
    service.embeddings = mock_embeddings

    repo = MagicMock()
    repo.owner.login = "owner"
    repo.name = "repo"

    mock_tree = MagicMock()
    elem1 = MagicMock()
    elem1.type = "blob"
    elem1.path = "src/main.py"

    elem2 = MagicMock()
    elem2.type = "blob"
    elem2.path = "src/utils.py"

    elem3 = MagicMock()
    elem3.type = "blob"
    elem3.path = "styles.css"

    mock_tree.tree = [elem1, elem2, elem3]
    repo.get_git_tree.return_value = mock_tree

    file1 = MagicMock()
    file1.decoded_content = b"def hello(): pass"

    file2 = MagicMock()
    file2.decoded_content = b"def add(x, y): return x + y"

    def mock_get_contents(path, ref) -> MagicMock:
        if path == "src/main.py":
            return file1
        elif path == "src/utils.py":
            return file2
        raise ValueError("Unknown path")

    repo.get_contents.side_effect = mock_get_contents

    result = await service.index_full_repo(repo)

    assert result.files_indexed == 2
    assert len(result.files_skipped) == 1
    assert result.files_skipped[0]["file"] == "styles.css"
    assert result.files_skipped[0]["reason"] == "unsupported language"


@pytest.mark.asyncio
async def test_index_full_repo_skips_blobs_on_parse_error() -> None:
    """Test index_full_repo skips a file when parse_functions raises an exception."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    repo = MagicMock()
    repo.owner.login = "owner"
    repo.name = "repo"

    mock_tree = MagicMock()
    elem1 = MagicMock()
    elem1.type = "blob"
    elem1.path = "src/broken.py"
    mock_tree.tree = [elem1]
    repo.get_git_tree.return_value = mock_tree

    file1 = MagicMock()
    file1.decoded_content = b"def invalid syntax"
    repo.get_contents.return_value = file1

    with patch.object(
        service, "_parse_functions", side_effect=Exception("AST parse error")
    ):
        result = await service.index_full_repo(repo)

    assert result.files_indexed == 0
    assert len(result.files_skipped) == 1
    assert result.files_skipped[0]["file"] == "src/broken.py"
    assert "parse error" in result.files_skipped[0]["reason"]


@pytest.mark.asyncio
async def test_index_full_repo_skips_on_embed_upsert_failure():
    """Test index_full_repo logs and skips a file if _embed_and_upsert fails."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    repo = MagicMock()
    repo.owner.login = "Owner"
    repo.name = "Repo"

    mock_tree = MagicMock()
    elem1 = MagicMock()
    elem1.type = "blob"
    elem1.path = "src/main.py"
    mock_tree.tree = [elem1]
    repo.get_git_tree.return_value = mock_tree

    file1 = MagicMock()
    file1.decoded_content = b"def run():\n    pass"
    repo.get_contents.return_value = file1

    with (
        patch.object(
            service,
            "_parse_functions",
            return_value=[{"name": "run", "signature": "def run()", "calls": []}],
        ),
        patch.object(
            service,
            "_embed_and_upsert",
            side_effect=Exception("Pinecone connection lost"),
        ),
    ):
        result = await service.index_full_repo(repo)

    assert result.files_indexed == 0
    assert len(result.files_skipped) == 1
    assert result.files_skipped[0]["file"] == "src/main.py"
    assert "failed to embed and upsert" in result.files_skipped[0]["reason"]


@pytest.mark.asyncio
@patch("src.services.codebase_index_service.asyncio.sleep")
async def test_index_full_repo_with_delay(mock_sleep):
    """Test index_full_repo applies rate limit delay between files."""
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    repo = MagicMock()
    repo.owner.login = "Owner"
    repo.name = "Repo"

    mock_tree = MagicMock()
    elem1 = MagicMock()
    elem1.type = "blob"
    elem1.path = "src/main.py"
    mock_tree.tree = [elem1]
    repo.get_git_tree.return_value = mock_tree

    file1 = MagicMock()
    file1.decoded_content = b"def run():\n    pass"
    repo.get_contents.return_value = file1

    with (
        patch.object(
            service,
            "_parse_functions",
            return_value=[{"name": "run", "signature": "def run()", "calls": []}],
        ),
        patch.object(
            service,
            "_embed_and_upsert",
            return_value=None,
        ),
    ):
        result = await service.index_full_repo(repo, delay_seconds=2.5)

    assert result.files_indexed == 1
    mock_sleep.assert_called_once_with(2.5)


# ==========================================
# FILE-LEVEL (ONE VECTOR PER FILE) TESTS
# ==========================================


def test_build_file_chunk_markdown_lists_headings():
    service = CodebaseIndexService()

    chunk = service._build_file_chunk(
        "docs/README.md", "# Title\n\nintro\n\n## Setup\n\nsteps"
    )

    assert chunk["kind"] == "file"
    assert chunk["calls"] == []
    assert chunk["signature"].startswith("file: docs/README.md")
    assert "headings: Title; Setup" in chunk["signature"]


def test_build_file_chunk_yaml_lists_top_level_keys():
    service = CodebaseIndexService()

    chunk = service._build_file_chunk(
        ".github/workflows/ci.yml",
        "name: CI\non:\n  push:\njobs:\n  test:\n    runs-on: x\n",
    )

    assert "keys: name, on, jobs" in chunk["signature"]


def test_build_file_chunk_json_lists_top_level_keys():
    service = CodebaseIndexService()

    chunk = service._build_file_chunk(
        "package.json", '{"name": "x", "scripts": {"test": "t"}, "version": "1"}'
    )

    assert "keys: name, scripts, version" in chunk["signature"]


def test_build_file_chunk_invalid_json_falls_back_to_head():
    service = CodebaseIndexService()

    chunk = service._build_file_chunk("tsconfig.json", '{ // comment\n "a": 1 }')

    assert "keys:" not in chunk["signature"]
    assert "// comment" in chunk["signature"]


def test_build_file_chunk_truncates_long_content():
    service = CodebaseIndexService()

    chunk = service._build_file_chunk("notes.md", "x" * 50_000)

    assert len(chunk["signature"]) < 1_000


def test_chunks_for_non_code_file_skips_excluded_and_oversized():
    service = CodebaseIndexService()

    chunks, reason = service._chunks_for_non_code_file("pnpm-lock.yaml", "a: 1")
    assert chunks == []
    assert reason is not None and "excluded" in reason

    chunks, reason = service._chunks_for_non_code_file("data.json", "x" * 300_000)
    assert chunks == []
    assert reason == "file too large to index"

    chunks, reason = service._chunks_for_non_code_file("README.md", "# Hi")
    assert len(chunks) == 1
    assert reason is None


@pytest.mark.asyncio
async def test_embed_and_upsert_file_chunk_id_and_metadata():
    service = CodebaseIndexService()
    service.index = MagicMock()
    service.pc = MagicMock()
    service.embeddings = MagicMock()
    service.embeddings.aembed_documents = AsyncMock(return_value=[[0.1, 0.2]])
    chunk = {"kind": "file", "name": "", "signature": "file: README.md", "calls": []}

    await service._embed_and_upsert([chunk], "owner__repo", "README.md")

    vector_id, _, metadata = service.index.upsert.call_args.kwargs["vectors"][0]
    assert vector_id == "owner__repo:README.md"
    assert metadata["kind"] == "file"
    assert metadata["language"] == "markdown"
    assert metadata["calls"] == []


@pytest.mark.asyncio
async def test_index_full_repo_indexes_markdown_yaml_json_and_skips_lockfiles():
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    repo = MagicMock()
    repo.owner.login = "Owner"
    repo.name = "Repo"
    contents = {
        "README.md": b"# Project",
        "ci.yml": b"name: CI\n",
        "package.json": b'{"name": "x"}',
        "pnpm-lock.yaml": b"lockfileVersion: 9\n",
    }
    elements = []
    for path in contents:
        elem = MagicMock()
        elem.type = "blob"
        elem.path = path
        elements.append(elem)
    repo.get_git_tree.return_value = MagicMock(tree=elements)

    def get_contents(path, ref):
        return MagicMock(decoded_content=contents[path])

    repo.get_contents.side_effect = get_contents

    with patch.object(
        service, "_embed_and_upsert", new_callable=AsyncMock
    ) as mock_embed:
        result = await service.index_full_repo(repo)

    assert result.files_indexed == 3
    assert [c.args[2] for c in mock_embed.call_args_list] == [
        "README.md",
        "ci.yml",
        "package.json",
    ]
    assert [s["file"] for s in result.files_skipped] == ["pnpm-lock.yaml"]


@pytest.mark.asyncio
async def test_index_full_repo_code_file_without_functions_gets_file_chunk():
    service = CodebaseIndexService()
    service.pc = MagicMock()
    service.index = MagicMock()
    service.embeddings = MagicMock()

    repo = MagicMock()
    repo.owner.login = "Owner"
    repo.name = "Repo"
    elem = MagicMock()
    elem.type = "blob"
    elem.path = "packages/agent/src/chatAgent.ts"
    repo.get_git_tree.return_value = MagicMock(tree=[elem])
    repo.get_contents.return_value = MagicMock(
        decoded_content=b"export const chatAgent = {}"
    )

    with (
        patch.object(service, "_parse_functions", return_value=[]),
        patch.object(
            service, "_embed_and_upsert", new_callable=AsyncMock
        ) as mock_embed,
    ):
        result = await service.index_full_repo(repo)

    assert result.files_indexed == 1
    chunks = mock_embed.call_args.args[0]
    assert chunks[0]["kind"] == "file"
    assert "packages/agent/src/chatAgent.ts" in chunks[0]["signature"]


@pytest.mark.asyncio
@patch.object(CodebaseIndexService, "is_available", return_value=True)
async def test_search_codebase_results_include_kind(mock_is_available):
    service = CodebaseIndexService()
    service.index = MagicMock()
    service.embeddings = MagicMock()
    service.embeddings.aembed_query = AsyncMock(return_value=[0.1] * 4)
    file_match = MagicMock(score=0.9)
    file_match.metadata = {
        "file_path": "README.md",
        "function_name": "",
        "text": "file: README.md\ncalls: ",
        "calls": [],
        "kind": "file",
    }
    func_match = MagicMock(score=0.8)
    func_match.metadata = {
        "file_path": "a.py",
        "function_name": "f",
        "text": "def f()\ncalls: ",
        "calls": [],
    }  # legacy vector without "kind"
    service.index.query.return_value = MagicMock(matches=[file_match, func_match])

    results = await service.search_codebase("readme", "owner__repo")

    assert [r["kind"] for r in results] == ["file", "function"]
