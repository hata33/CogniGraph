import os
import tempfile
from pathlib import Path

# 必须在导入 app 之前设置：app.core.db 在导入时就创建引擎
_TMP = Path(tempfile.mkdtemp(prefix="cognigraph-test-"))
os.environ["CG_DATABASE_URL"] = f"sqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["CG_DATA_DIR"] = str(_TMP)
os.environ["CG_UPLOAD_DIR"] = str(_TMP / "uploads")
os.environ.pop("DEEPSEEK_API_KEY", None)
os.environ.pop("DASHSCOPE_API_KEY", None)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.db import Base, engine
from app.llm.gateway import LLMGateway
from app.llm.registry import get_registry, load_registry
from app.main import app


@pytest.fixture(autouse=True)
def _clean_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def db():
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    s = Session()
    try:
        yield s
    finally:
        s.close()


FIXTURE_MODELS = Path(__file__).parent / "fixtures" / "models.yaml"


@pytest.fixture(autouse=True)
def _no_test_keys(monkeypatch):
    """每个测试开始前清掉测试密钥，需要密钥的测试自行设置。"""
    monkeypatch.delenv("TEST_CHAT_KEY", raising=False)
    monkeypatch.delenv("TEST_REASON_KEY", raising=False)


@pytest.fixture
def registry():
    return load_registry(FIXTURE_MODELS)


@pytest.fixture
def gateway():
    return LLMGateway(get_registry())


@pytest.fixture
def client():
    # conftest 顶部已清掉密钥环境变量：分类步骤会自动跳过，测试不触网
    with TestClient(app) as c:
        yield c


# ---------- 共享 RAG 检索 fixture（test_rag / test_rewrite_rerank 等复用） ----------

import pytest  # noqa: E402

from app.rag.bm25 import BM25Index  # noqa: E402
from app.rag.retriever import ChunkMeta, Retriever  # noqa: E402
from app.rag.vector import HashingEmbedder, VectorIndex  # noqa: E402

RAG_DOCS = {
    "d1": "投资企业资产负债率超过百分之七十五应发出预警",
    "d2": "企业营业收入同比下降超过百分之二十需要关注",
    "d3": "AI Agent 平台的上下文工程",
    "d4": "资产负债率 = 总负债 / 总资产",
}


@pytest.fixture
def retriever():
    e = HashingEmbedder(dim=128)
    bm25, vec = BM25Index(), VectorIndex(embedder=e)
    meta = {}
    for k, v in RAG_DOCS.items():
        bm25.add(k, v)
        vec.add(k, v)
        meta[k] = ChunkMeta(
            id=int(k[1:]),
            document_id=1 if k != "d2" else 2,
            filename="a.pdf",
            content=v,
            category="fin" if k != "d3" else "tech",
        )
    return Retriever(bm25=bm25, vector=vec, meta=meta)
