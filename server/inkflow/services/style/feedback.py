"""任务反馈：打分 + 最终稿保存 + diff 指标。"""
import difflib

from inkflow.db import get_session
from inkflow.models import Feedback, GenerationJob, GenerationVersion, TitleCandidate, VersionType


def save_feedback(job_id: int, rating: int, comment: str, final_content: str,
                  selected_title_id: int | None) -> Feedback:
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")

        generated_content = job.article_markdown or ""
        if not final_content:
            final_content = generated_content

        matcher = difflib.SequenceMatcher(None, generated_content, final_content)
        diff = list(matcher.get_opcodes())

        added: list[str] = []
        removed: list[str] = []
        changed_count = 0
        for tag, i1, i2, j1, j2 in diff:
            if tag in ("replace", "delete"):
                removed.append(generated_content[i1:i2])
            if tag in ("replace", "insert"):
                added.append(final_content[j1:j2])
            if tag == "replace":
                changed_count += 1

        fb = Feedback(
            job_id=job_id,
            rating=rating,
            comment=comment or None,
            final_title_id=selected_title_id,
            final_content=final_content,
            diff_json={
                "similarity_ratio": round(matcher.ratio(), 3),
                "added_lines": len([ln for ln in added if ln.strip()]),
                "removed_lines": len([ln for ln in removed if ln.strip()]),
                "changed_line_count": changed_count,
            },
            metrics_json={"rating": rating},
        )
        session.add(fb)

        job.rating = rating
        job.feedback_comment = comment
        if final_content != generated_content:
            job.final_content = final_content
        if selected_title_id:
            job.selected_title_id = selected_title_id
            tc = session.get(TitleCandidate, selected_title_id)
            if tc:
                tc.selected = True
                session.add(tc)
        session.add(job)
        session.add(GenerationVersion(job_id=job_id, version_type=VersionType.final.value, content=final_content))

        session.commit()
        session.refresh(fb)
        return fb
    finally:
        session.close()


def list_feedback(limit: int = 100) -> list[Feedback]:
    session = get_session()
    try:
        from sqlmodel import col

        return session.exec(
            select(Feedback).order_by(col(Feedback.id).desc()).limit(limit)
        ).all()
    finally:
        session.close()
