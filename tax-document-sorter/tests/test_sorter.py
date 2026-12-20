import io
import tempfile
import unittest
from pathlib import Path
from email.message import EmailMessage
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tax_sorter as t

# All identifiers and contact details below are synthetic.
INVOICE="""Tax Invoice
From: Apple
Billed to: South Africa
INVOICE DATE
09 Mar 2024
SEQUENCE NO.
2-987654321
ORDER ID
ABC123XYZ
DOCUMENT NO.
123456789012
iCloud+
iCloud+ with 200 GB of storage
Subtotal R52.17
VAT charged at 15% R7.82
TOTAL R59.99
Visa .... 9876
Privacy policy
"""
def make_pdf(text):
    # Minimal PDF with Helvetica text lines, independent of external fixture files.
    ops=["BT /F1 10 Tf 40 760 Td 13 TL"]
    for line in text.splitlines():
        escaped=line.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
        ops.append("("+escaped+") Tj T*")
    ops.append("ET")
    stream="\n".join(ops).encode("latin-1")
    objects=[
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream"]
    out=bytearray(b"%PDF-1.4\n"); offsets=[0]
    for i,obj in enumerate(objects,1):
        offsets.append(len(out)); out.extend(f"{i} 0 obj\n".encode()+obj+b"\nendobj\n")
    xref=len(out); out.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets[1:]: out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(out)

class SorterTests(unittest.TestCase):
    def test_sample(self):
        r=t.parse(INVOICE)
        self.assertEqual((r.invoice_date,r.company,r.tax_year,r.total,r.currency,r.last4,r.product,r.document_no,r.sequence_no),("2024-03-09","Apple","2024-2025","59.99","ZAR","9876","iCloud200GB","123456789012","2-987654321"))
        self.assertIn("123456789012",t.stem(r,"x"))
        self.assertNotIn("Privacy policy",t.clean(INVOICE))
    def test_dates(self):
        self.assertEqual(t.tax_year("SA","2024-02-29"),"2023-2024")
        self.assertEqual(t.tax_year("US","2025-12-31"),"2025")
        self.assertEqual(t.parse_date("03/09/2024","US"),"2024-03-09")
        self.assertEqual(t.parse_date("03/09/2024","SA"),"2024-09-03")
        self.assertEqual(t.parse_date("03/09/2024",""),"")
        self.assertEqual(t.parse_date("2024-03-09","SA"),"2024-03-09")
    def test_no_false_match(self):
        a=t.parse(INVOICE); b=t.parse(INVOICE.replace("123456789012","123456789013"))
        self.assertFalse(t.same_invoice(a,b))
        self.assertFalse(t.same_invoice(t.Record(),t.Record()))
        self.assertFalse(t.same_invoice(a,t.parse(INVOICE.replace("R59.99","R79.99"))))
        self.assertFalse(t.same_invoice(a,t.parse(INVOICE.replace("Tax Invoice","Credit Note"))))
    def test_region_conflict(self):
        r=t.parse(INVOICE+"\nUnited States")
        self.assertEqual(r.region,""); self.assertTrue(r.note)
    def test_sender_and_html(self):
        msg=EmailMessage(); msg["From"]="Billing <invoices@billing.example.co.za>"; msg.set_content("<p>Invoice Date: 2024-03-09</p><p>Tax Invoice</p><p>South Africa</p><p>Invoice No: AB123</p><p>Total ZAR 33.00</p>",subtype="html")
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"test.eml"; f.write_bytes(msg.as_bytes())
            r=t.extract_record(f)
            self.assertEqual(r.company,"Example"); self.assertEqual(r.document_no,"AB123")
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d); source=base/"source"; source.mkdir(); out=base/"output"
            pdf=make_pdf(INVOICE); (source/"a.pdf").write_bytes(pdf); (source/"b.pdf").write_bytes(pdf)
            msg=EmailMessage(); msg["From"]="Billing <billing@apple.com>"; msg.set_content(INVOICE)
            (source/"c.eml").write_bytes(msg.as_bytes())
            (source/"bad.pdf").write_bytes(b"not pdf")
            rows=t.run(source,out,"preview",keep_log=False)
            self.assertFalse(out.exists()); self.assertEqual(len(list(source.iterdir())),4)
            rows=t.run(source,out,"copy")
            self.assertEqual([r["status"] for r in rows],["FILE","EXACT","REVIEW","MATCH"])
            primary=rows[0]["target"]; self.assertTrue(primary.exists())
            self.assertEqual(primary.parent,rows[1]["target"].parent)
            self.assertIn("(Duplicate)",rows[1]["target"].name)
            review_group=rows[-1]["target"].parent
            self.assertEqual(len(list(review_group.glob("*.pdf"))),1)
            self.assertEqual(len(list(review_group.glob("*.eml"))),1)
            self.assertEqual(primary.read_bytes(),pdf)
            self.assertEqual(len(list(source.iterdir())),4)
            again=t.run(source,out,"copy",keep_log=False)
            self.assertEqual([r["status"] for r in again],["SKIP"]*4)
    def test_attachment(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"attached.eml"; m=EmailMessage(); m["From"]="Billing <billing@apple.com>"; m.set_content("Please see attached.")
            m.add_attachment(make_pdf(INVOICE),maintype="application",subtype="pdf",filename="invoice.pdf"); p.write_bytes(m.as_bytes())
            r=t.extract_record(p); self.assertEqual(r.document_no,"123456789012"); self.assertEqual(r.invoice_date,"2024-03-09")
    def test_msg_adapter(self):
        # Simulated extract-msg adapter; real Outlook binary fixtures require Windows/exported data.
        import types
        from unittest.mock import patch
        class FakeMessage:
            sender="Apple <billing@apple.com>"
            body=INVOICE
            attachments=[]
            closed=False
            def close(self): self.closed=True
        fake=FakeMessage()
        module=types.SimpleNamespace(openMsg=lambda path:fake)
        with patch.dict(sys.modules,{"extract_msg":module}):
            r=t.extract_record(Path("sample.msg"))
        self.assertTrue(fake.closed)
        self.assertEqual(r.document_no,"123456789012")
    def test_nested_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): t.run(Path(d),Path(d)/"out")
    def test_move(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d); source=base/"source"; source.mkdir()
            (source/"a.pdf").write_bytes(make_pdf(INVOICE))
            rows=t.run(source,base/"output","move",keep_log=False)
            self.assertFalse((source/"a.pdf").exists()); self.assertTrue(rows[0]["target"].exists())
    def test_email_date_not_used(self):
        r=t.parse("From: Apple\nDate: 2024-08-16\nTax Invoice\nSouth Africa\nTOTAL R59.99")
        self.assertFalse(r.invoice_date)
    def test_payment(self):
        self.assertEqual(t.payment_for("Visa transaction 2024"),("",""))
        self.assertEqual(t.payment_for("Visa ending in 1234"),("Visa","1234"))
        self.assertEqual(t.safe("CON"),"_CON")

if __name__=="__main__": unittest.main()
