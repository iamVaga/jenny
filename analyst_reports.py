"""Analyst exports generated from authorized, persisted snapshots."""

from io import BytesIO


def report_rows(snapshot, events):
    report = snapshot["report"]
    yield ["Workspace", snapshot["workspace"]]
    yield ["Snapshot", snapshot["id"]]
    yield ["Data cutoff", snapshot["options"]["as_of"]]
    yield ["Reconstructed ARR", report["arr"], report["currency"]]
    yield ["Reconstructed MRR", report["mrr"], report["currency"]]
    yield ["Code", "Check", "Status", "Expected", "Observed", "Methodology", "Evidence"]
    for test in report["tests"]:
        refs = test.get("evidence_refs", [])
        yield [test["code"], test["title"], test["status"], test.get("expected"), test.get("observed"),
               test.get("methodology"), f"{len(refs)} source references"]
    yield ["Finding", "Outcome", "Explanation", "Amount", "Evidence"]
    for test in report["tests"]:
        for entry in test.get("exceptions", []):
            refs = "; ".join(f"{ref['file']} line {ref['line']}" for ref in entry["evidence"][:12])
            if len(entry["evidence"]) > 12:
                refs += " (more in JSON evidence)"
            yield [entry["id"], entry["status"], entry["reason"], entry.get("exposure"), refs]
    yield ["Unresolved evidence checks", ", ".join(test["code"] for test in report["tests"]
                                                   if test["status"] == "INSUFFICIENT_EVIDENCE")]
    yield ["Analyst activity", "Actor", "Action", "Note", "Timestamp"]
    for event in events:
        yield [event["target"], event["actor"], event["action"], event["note"], event["created"]]


def xlsx(snapshot, events):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Verification"
    sheet.freeze_panes = "A2"
    for row in report_rows(snapshot, events):
        sheet.append([str(value) if value is not None else "" for value in row])
        for cell in sheet[sheet.max_row]:
            if cell.value is not None:
                cell.data_type = "s"
    for column in "ABCDEFG":
        sheet.column_dimensions[column].width = 30
    target = BytesIO()
    workbook.save(target)
    return target.getvalue()


def pdf(snapshot, events):
    from xml.sax.saxutils import escape

    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    target = BytesIO()
    styles = getSampleStyleSheet()
    story = [Paragraph("JENNY Financial Verification", styles["Title"])]
    for row in report_rows(snapshot, events):
        line = " | ".join(str(value) for value in row if value is not None and value != "")
        story.extend([Paragraph(escape(line), styles["BodyText"]), Spacer(1, 5)])
    SimpleDocTemplate(target, title="JENNY Financial Verification").build(story)
    return target.getvalue()
