"""Teacher API: past lessons, report and CSV export."""

import csv
import io
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from ..context import AppContext
from ..live import LETTERS
from ..report import build_report
from ..util import school_time


def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()
    db = ctx.db

    # past lessons / reports
    @router.get("/api/teacher/sessions")
    async def list_sessions(course_id: int | None = None, archived: bool = False,
                            t=Depends(ctx.teacher_auth)):
        """Ended lessons of one course, or (archived=true) of deleted courses."""
        sql = ("SELECT s.id, s.started_at, s.ended_at, s.course_id, c.name AS course, "
               "(SELECT COUNT(*) FROM rounds r WHERE r.session_id=s.id) AS rounds "
               "FROM sessions s JOIN courses c ON c.id=s.course_id "
               "WHERE s.teacher_id=? AND s.ended_at IS NOT NULL ")
        args = [t["id"]]
        if course_id is not None:
            sql += "AND s.course_id=? "
            args.append(course_id)
        elif archived:
            sql += "AND c.archived=1 "
        # no limit needed: lessons are deleted after RETENTION_DAYS; the UI pages
        return db.q(sql + "ORDER BY s.started_at DESC", *args)

    @router.get("/api/teacher/sessions/{session_id}/report")
    async def session_report(session_id: int, t=Depends(ctx.teacher_auth)):
        return build_report(ctx, t, session_id)

    @router.get("/api/teacher/sessions/{session_id}/csv")
    async def session_csv(session_id: int, t=Depends(ctx.teacher_auth)):
        rep = build_report(ctx, t, session_id)
        tr = ctx.tr(t["lang"])  # the CSV follows the language of the teacher's school
        buf = io.StringIO()
        # BOM + ';' (German) / ',' (English): opens correctly in the local Excel
        w = csv.writer(buf, delimiter=tr("csv.delimiter"))
        w.writerow([tr(f"csv.{k}") for k in ("course", "date", "round", "question",
                    "correct_answer", "nickname", "answer", "answer_text", "correct", "seconds")])
        started = school_time(rep["started_at"])
        date = started.strftime(tr("csv.date_format"))
        for i, r in enumerate(rep["rounds"]):
            text = r["text"] or (tr("csv.quick_abcd") if r["kind"] == "abcd" else
                                 tr("csv.quick_tf") if r["kind"] == "tf" else "")
            corr = r["correct"]
            corr_txt = "" if corr is None else f"{LETTERS[corr]}: {r['options'][corr]}"
            for d in rep["devices"]:
                c = d["cells"][i]
                if c is None:
                    continue
                if c["answer"] is None:
                    w.writerow([rep["course"], date, r["idx"], text, corr_txt, d["nickname"],
                                "", tr("csv.no_answer"), "", ""])
                    continue
                opt = r["options"][LETTERS.index(c["answer"])]
                ok = "" if c["ok"] is None else tr("csv.yes" if c["ok"] else "csv.no")
                w.writerow([rep["course"], date, r["idx"], text, corr_txt, d["nickname"],
                            c["answer"], opt, ok, str(c["seconds"]).replace(".", tr("csv.decimal"))])
        fname = f"wissma_{rep['course']}_{started.date().isoformat()}.csv"
        fname = re.sub(r"[^\w.\- ]", "_", fname)
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"})

    return router
