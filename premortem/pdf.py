"""Small text-report exporter using PDF's built-in Helvetica font."""
from textwrap import wrap


def export_pdf(report: dict) -> bytes:
    calc = report["calculation"]
    strategy = report["strategy"]
    lines = [
        "PREMORTEM AI | Failure-prevention report", report["project"]["title"],
        f"{calc['recommendation']} | Resilience {calc['score']}/100 | Range {calc['range'][0]}-{calc['range'][1]}",
        f"Completeness {calc['completeness']}% | Currency {report['project']['currency']}",
        "Scenario estimates depend on project inputs and model assumptions. No external verification.",
        "Legal findings are issue spotting, not legal advice.",
        *(["DEMONSTRATION ANALYST OUTPUT"] if report["mock"] else []),
        *(["PARTIAL ANALYSIS"] if report["partial"] else []),
        "", strategy["verdict"], "", "PRIORITY RISKS",
    ]
    evidence = {entry["id"]: entry["label"] for entry in report["evidence"]}
    for risk in report["risks"]:
        labels = ", ".join(evidence.get(key, key) for key in risk["supporting_assumption_ids"])
        lines.extend([f"{risk['title']} | {risk['category']} | priority {risk['priority']}", risk["description"],
                      "Evidence: " + labels, "Validation: " + risk["validation_test"], ""])
    lines.extend(["FINANCIAL STRESS TESTS", f"Runway: {calc['baseline']['runway']} months in an 18-month horizon"
                  if calc["financial_modeled"] else "Runway unavailable: add budget and recurring costs."])
    if calc["financial_modeled"]:
        lines.extend(f"{name}: {result['runway']} months" for name, result in calc["stress"].items())
    lines.extend(["", "SEVEN-DAY PLAN", *strategy["seven_days"], "", "THIRTY-DAY PLAN",
                  *strategy["thirty_days"], "", "REVISED STRATEGY", strategy["revised_strategy"]])
    wrapped = [line for part in lines for line in (wrap(part, width=90) or [""])]
    pages = [wrapped[index:index+51] for index in range(0, len(wrapped), 51)]
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{4 + index*2} 0 R' for index in range(len(pages)))}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    for index, lines_ in enumerate(pages):
        commands = [b"BT /F1 10 Tf 14 TL 48 780 Td"]
        for line in lines_:
            safe = line.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
            commands.append(b"(" + safe + b") Tj T*")
        stream = b"\n".join(commands + [b"ET"])
        objects.extend([f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {5+index*2} 0 R >>".encode(),
                        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"])
    document = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for index, payload in enumerate(objects, 1):
        offsets.append(len(document))
        document.extend(f"{index} 0 obj\n".encode() + payload + b"\nendobj\n")
    xref = len(document)
    document.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        document.extend(f"{offset:010d} 00000 n \n".encode())
    document.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(document)
