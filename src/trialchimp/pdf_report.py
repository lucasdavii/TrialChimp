"""Offline PDF rendering of the shared, sanitized report model."""

from importlib.resources import files
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from trialchimp.presentation import LABELS
from trialchimp.report import diagnostic_for, http_label

INK = HexColor("#18231d")
MUTED = HexColor("#46574d")
LINE = HexColor("#d8e3da")
PANEL = HexColor("#f3f5f3")
ACCENT = HexColor("#bfff42")
OUTCOME_COLORS = {
    "passed": HexColor("#164c2d"),
    "failed": HexColor("#842621"),
    "communication_error": HexColor("#842621"),
    "inconclusive": HexColor("#684100"),
    "interrupted": HexColor("#684100"),
    "not_run": HexColor("#404b50"),
}
BODY = ParagraphStyle("Body", fontName="Helvetica", fontSize=10, leading=14, textColor=INK)
SMALL = ParagraphStyle("Small", parent=BODY, fontSize=9, leading=12)
HEADING = ParagraphStyle("Heading", parent=BODY, fontName="Helvetica-Bold", fontSize=14, leading=18,
                         spaceBefore=14, spaceAfter=6, keepWithNext=True)
CASE_HEADING = ParagraphStyle("Case heading", parent=HEADING, fontSize=11, leading=15,
                              spaceBefore=8, spaceAfter=3)
TABLE_CAPTION = ParagraphStyle("Table caption", parent=HEADING, keepWithNext=False, spaceBefore=0)
NOTE = ParagraphStyle("Note", parent=SMALL, textColor=MUTED, spaceBefore=5)
DETAIL = ParagraphStyle("Detail", parent=BODY, spaceAfter=3)
CELL_HEADING = ParagraphStyle("Cell heading", parent=SMALL, fontName="Helvetica-Bold", textColor=white)
OUTCOME_STYLES = {key: ParagraphStyle(key, parent=SMALL, fontName="Helvetica-Bold", textColor=color)
                  for key, color in OUTCOME_COLORS.items()}


def plain(value, style=BODY):
    # Paragraph interpreta marcação. Só passa texto escapado do modelo.
    return Paragraph(escape(str(value)), style)


def fact(label, value):
    return Paragraph(f"<b>{escape(label)}:</b> {escape(str(value))}", DETAIL)


def overview(report, width):
    totals = report["totals"]
    counts = report["counts"]
    summary = [("Planned", totals["planned"]), ("Executed", totals["executed"])]
    summary.extend((label, counts[outcome]) for outcome, label in LABELS.items())
    cells = [fact(label, number) for label, number in summary]
    rows = [cells[start:start + 3] for start in range(0, len(cells), 3)]
    rows[-1].extend([""] * (3 - len(rows[-1])))
    cards = Table(rows, colWidths=[width / 3] * 3, style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PANEL),
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    run = report["run"]
    metadata = [
        (("Command started (UTC)", run["started_at_utc"]), ("Engine duration", f'{run["duration_seconds"]} s')),
        (("Target", run["target"]), ("Failure policy", run["policy"])),
        (("Exit code", run["exit_code"]), ("Stop reason", run["stop_reason"])),
    ]
    cells = [[fact(label, value) if value is not None else "" for label, value in pair] for pair in metadata]
    facts_table = Table(cells, colWidths=[width / 2] * 2, style=TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    content = [plain("Run overview", HEADING), cards, Spacer(1, 8), facts_table]
    optional = (("TrialChimp", "trialchimp_version"), ("OpenAPI SHA-256", "openapi_sha256"),
                ("Run recommendation", "recommendation"))
    content.extend(fact(label, run[key]) for label, key in optional if run.get(key) is not None)
    if counts["interrupted"]:
        content.append(plain("Executed includes interrupted attempts with an unknown outcome.", NOTE))
    return content


def cases_table(cases, width):
    columns = ("Case", "Method", "Outcome", "Configured HTTP", "Observed HTTP", "Diagnostic")
    # A legenda fica com o cabeçalho e a primeira linha, sem empurrar a tabela inteira para outra página.
    rows = [[plain("Cases", TABLE_CAPTION), "", "", "", "", ""],
            [plain(column, CELL_HEADING) for column in columns]]
    missing = {"not_run": "Not sent", "interrupted": "Outcome unknown"}
    for case in cases:
        outcome = case["outcome"]
        expected = case["expected_http"]
        observed = case["observed_http"]
        diagnostic = diagnostic_for(case)
        reason = case["reason"]
        rows.append([
            plain(case["case"] or "-", SMALL), plain(case["method"] or "-", SMALL),
            plain(LABELS[outcome], OUTCOME_STYLES[outcome]),
            plain(http_label(expected) if expected is not None else "-", SMALL),
            plain(http_label(observed) if observed is not None else missing.get(outcome, "-"), SMALL),
            plain(f"{diagnostic} ({reason})" if diagnostic and reason else diagnostic or reason or "-", SMALL),
        ])
    return Table(rows, colWidths=[width * fraction for fraction in (0.07, 0.10, 0.17, 0.16, 0.16, 0.34)],
                 repeatRows=(1,), rowSplitRange=(3, -1), spaceBefore=12, style=TableStyle([
                     ("SPAN", (0, 0), (-1, 0)), ("LEFTPADDING", (0, 0), (-1, 0), 0),
                     ("BACKGROUND", (0, 1), (-1, 1), INK),
                     ("ROWBACKGROUNDS", (0, 2), (-1, -1), (white, PANEL)),
                     ("VALIGN", (0, 0), (-1, -1), "TOP"),
                     ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
                     ("TOPPADDING", (0, 0), (-1, -1), 5),
                     ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                 ]))


def technical_evidence(cases):
    content = [plain("Technical evidence", HEADING)]
    for case in cases:
        evidence = case["evidence"]
        source = escape(case["status_expectation_source"])
        contract = "Yes" if evidence["contract_selected"] else "No"
        context = Paragraph(f"<b>Status expectation source:</b> {source} &nbsp;&nbsp; "
                            f"<b>Contract selected:</b> {contract}", DETAIL)
        fields = [
            ("Response origin", evidence["response_origin"]),
            ("Rule", evidence["rule"]),
            ("Expected kind", evidence["expected_kind"]),
            ("Observed kind", evidence["observed_kind"]),
            ("Recommended next step", case["recommendation"]),
        ]
        content.append(KeepTogether([
            plain(f'Case {case["case"] or "-"}', CASE_HEADING), context,
            *(fact(label, value) for label, value in fields if value is not None),
        ]))
    return content


def render_pdf(report):
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=89,
                                 bottomMargin=42, title="TrialChimp test report", author="TrialChimp",
                                 pageCompression=1)
    width = document.width - 12  # O frame do Platypus usa 6 pt de margem interna de cada lado.
    logo = ImageReader(BytesIO(files("trialchimp").joinpath("assets", "trialchimp-128.png").read_bytes()))
    profile = report["detail"].capitalize()

    def draw_page(canvas, doc):
        page_width, page_height = doc.pagesize
        left, right = doc.leftMargin, page_width - doc.rightMargin
        canvas.setFillColor(ACCENT)
        canvas.rect(left, page_height - 34, right - left, 3, stroke=0, fill=1)
        canvas.drawImage(logo, left, page_height - 80, width=40, height=40, mask="auto")
        canvas.setFillColor(INK)
        canvas.setFont("Helvetica-Bold", 18)
        canvas.drawString(left + 48, page_height - 56, "TrialChimp test report")
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 10)
        canvas.drawString(left + 48, page_height - 72, f"{profile} profile")
        canvas.setStrokeColor(LINE)
        canvas.line(left, 34, right, 34)
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(right, 21, f"Page {doc.page}")

    cases = report["cases"]
    story = overview(report, width)
    if cases:
        story.append(cases_table(cases, width))
    else:
        story.extend([plain("Cases", HEADING), plain("No cases recorded.")])
    if cases and report["detail"] == "technical":
        story.extend(technical_evidence(cases))
    story.append(KeepTogether([plain("Limitations", HEADING), *(plain(note, NOTE) for note in report["limitations"])]))
    document.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
    return output.getvalue()
