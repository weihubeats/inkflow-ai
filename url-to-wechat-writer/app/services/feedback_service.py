import difflib
from app.database import get_session
from app.models import GenerationJob, Feedback, TitleCandidate, GenerationVersion, VersionType


def _truncate(text: str, max_len: int) -> str:
    return text[:max_len] + "..." if len(text) > max_len else text

def save_feedback(job_id: int, rating: int, comment: str, final_content: str, selected_title_id: int | None) -> Feedback:
    session = get_session()
    try:
        return _save_feedback(session, job_id, rating, comment, final_content, selected_title_id)
    finally:
        session.close()


def _save_feedback(session, job_id: int, rating: int, comment: str, final_content: str, selected_title_id: int | None) -> Feedback:
    job = session.get(GenerationJob, job_id)
    if not job:
        raise ValueError(f"Job {job_id} not found")

    generated_content = job.article_markdown or ""
    if not final_content:
        final_content = generated_content

    # Compute diff
    matcher = difflib.SequenceMatcher(None, generated_content, final_content)
    diff = list(matcher.get_opcodes())

    added = []
    removed = []
    changed_count = 0
    for tag, i1, i2, j1, j2 in diff:
        if tag == "replace" or tag == "delete":
            removed.append(generated_content[i1:i2])
        if tag == "replace" or tag == "insert":
            added.append(final_content[j1:j2])
        if tag == "replace":
            changed_count += 1

    diff_json = {
        "similarity_ratio": round(matcher.ratio(), 3),
        "added_lines": len([l for l in added if l.strip()]),
        "removed_lines": len([l for l in removed if l.strip()]),
        "changed_line_count": changed_count,
    }

    fb = Feedback(
        job_id=job_id,
        rating=rating,
        comment=comment or None,
        final_title_id=selected_title_id,
        final_content=final_content,
        diff_json=diff_json,
        metrics_json={"rating": rating},
    )
    session.add(fb)

    # Update job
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

    # Save final version
    version = GenerationVersion(
        job_id=job_id,
        version_type=VersionType.final.value,
        content=final_content,
    )
    session.add(version)

    session.commit()
    return fb
