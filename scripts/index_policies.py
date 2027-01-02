import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base, PolicyChunk, SessionLocal, engine
from app.embeddings import embed_text

POLICIES_DIR = Path(__file__).resolve().parent.parent / "policies"


def parse_markdown_sections(path: Path) -> list[tuple[str, str, str]]:
    chunks: list[tuple[str, str, str]] = []
    current_title: str | None = None
    current_lines: list[str] = []

    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            content = "\n".join(current_lines).strip()
            if current_title and content:
                chunks.append((path.name, current_title, content))
            current_title = line[3:].strip()
            current_lines = []
        elif current_title is not None:
            current_lines.append(line)

    content = "\n".join(current_lines).strip()
    if current_title and content:
        chunks.append((path.name, current_title, content))

    return chunks


def index_policies() -> None:
    Base.metadata.create_all(bind=engine)
    rows_to_insert: list[PolicyChunk] = []

    for md_file in sorted(POLICIES_DIR.glob("*.md")):
        for source_file, section_title, content in parse_markdown_sections(md_file):
            embedding = embed_text(
                f"{section_title}\n{content}",
                task_type="RETRIEVAL_DOCUMENT",
            )
            rows_to_insert.append(
                PolicyChunk(
                    source_file=source_file,
                    section_title=section_title,
                    content=content,
                    embedding=embedding,
                )
            )

    db = SessionLocal()
    try:
        db.query(PolicyChunk).delete()
        db.add_all(rows_to_insert)
        db.commit()
        print(f"Indexed {len(rows_to_insert)} policy chunks.")
    finally:
        db.close()


if __name__ == "__main__":
    index_policies()