"""dXine Tax Document Sorter v4. Local, non-destructive by default."""
from __future__ import annotations
import argparse
import csv
import hashlib
import io
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, asdict, fields
from datetime import date, datetime
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html.parser import HTMLParser
from pathlib import Path
from decimal import Decimal, InvalidOperation

VERSION = "4.0.0"
EXTENSIONS = {".pdf", ".msg", ".eml"}
FREE_MAIL = {"gmail.com", "outlook.com", "hotmail.com", "live.com", "icloud.com", "yahoo.com", "aol.com", "proton.me"}
ALIASES = {"apple": "Apple", "microsoft": "Microsoft", "adobe": "Adobe", "amazon": "Amazon",
           "google": "Google", "paypal": "PayPal", "dropbox": "Dropbox", "openai": "OpenAI"}
TECH = re.compile(r"^(?:received|return-path|dkim-signature|authentication-results|mime-version|content-(?:type|transfer-encoding)|x-[\w-]+):", re.I)
FOOTER = re.compile(r"^(?:unsubscribe|manage preferences|view (?:this email )?in browser|copyright\b|all rights reserved|privacy policy\s*$|terms(?: of sale| and conditions)\s*$|apple account summary)", re.I)
MASK = re.compile(r"\b(?:\d[ -]?){12,19}\b")
DATE_PATTERN = r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}|\d{1,2}\s+[A-Za-z]{3,12}\s+\d{4}|[A-Za-z]{3,12}\s+\d{1,2},?\s+\d{4})"

@dataclass
class Record:
    company: str = ""
    invoice_date: str = ""
    region: str = ""
    tax_year: str = ""
    category: str = ""
    doc_type: str = ""
    document_no: str = ""
    sequence_no: str = ""
    order_id: str = ""
    product: str = ""
    payment_method: str = ""
    last4: str = ""
    currency: str = ""
    total: str = ""
    note: str = ""

class HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.parts = []; self.hidden = 0
    def handle_starttag(self, tag, attrs):
        if tag in {"script","style","head"}: self.hidden += 1
        if tag in {"p","div","br","tr","li","h1","h2","h3"}: self.parts.append("\n")
        if tag in {"td","th"}: self.parts.append(" ")
    def handle_endtag(self, tag):
        if tag in {"script","style","head"} and self.hidden: self.hidden -= 1
        if tag in {"p","div","tr","li"}: self.parts.append("\n")
    def handle_data(self, data):
        if not self.hidden: self.parts.append(data)

def html_text(html):
    if isinstance(html, bytes): html = html.decode("utf-8", "replace")
    p = HTMLText(); p.feed(html or ""); return "".join(p.parts)

def clean(text):
    text = unicodedata.normalize("NFKC", text or "").replace("\r\n","\n").replace("\r","\n")
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
    lines, continuation = [], False
    for original in text.splitlines():
        if TECH.match(original.strip()): continuation = True; continue
        if continuation and original.startswith((" ","\t")): continue
        continuation = False
        line = re.sub(r"[^\S\n]+"," ",original).strip()
        if not line or FOOTER.match(line) or re.fullmatch(r"https?://\S+", line): continue
        lines.append(line)
    return "\n".join(lines)

def match(text, pattern):
    m = re.search(pattern, text, re.I | re.M)
    return m.group(1).strip() if m else ""

def safe(value, limit=45, allow_id=False):
    value = str(value) if allow_id else MASK.sub("Redacted", str(value))
    value = re.sub(r"[\x00-\x1f<>:\"/\\|?*]", "-", value)
    value = re.sub(r"\s+","",value).strip(". -")
    value = value[:limit].rstrip(". ")
    if re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",value,re.I): value = "_" + value
    return value or "Unknown"

def normalize(value):
    return re.sub(r"[^a-z0-9]","", value.casefold())

def company_name(text, sender=""):
    explicit = match(text,r"^(?:merchant|seller|supplier|vendor|issued by|company)\s*[:\-]\s*([^\n]{2,100})$")
    header = sender or match(text,r"^From:\s*([^\n]+)")
    name, address = parseaddr(header)
    domain = address.rsplit("@",1)[-1].lower() if "@" in address else ""
    if domain and domain not in FREE_MAIL:
        labels = domain.split(".")
        root = labels[-3] if len(labels)>2 and ".".join(labels[-2:]) in {"co.za","org.za","co.uk","com.au","co.nz"} else labels[-2] if len(labels)>1 else labels[0]
        if root in ALIASES: return ALIASES[root]
        # Explicit vendor/merchant preferred for payment intermediaries and mailing services.
        if explicit: return explicit[:80]
        if root not in {"sendgrid","mailchimp","mailgun","amazonses"}:
            return root.replace("-"," ").title()
    if explicit: return explicit[:80]
    for value in (name, header if "@" not in header else ""):
        if value and normalize(value) in ALIASES: return ALIASES[normalize(value)]
        if value and "@" not in value and re.fullmatch(r"[\w&.,' -]{2,80}",value): return value
    # Known branded invoice patterns, not arbitrary product mentions.
    if re.search(r"^(?:Apple Account|Apple Distribution International|Apple Inc\.)\b", text,re.I|re.M): return "Apple"
    for candidate in text.splitlines()[:8]:
        if normalize(candidate) in ALIASES: return ALIASES[normalize(candidate)]
    return ""

def amount(text):
    # Prefer explicit grand/amount-paid/total (never subtotal or VAT lines).
    for label in (r"grand total|amount paid|total paid|invoice total|total amount",r"total|amount due"):
        matches = re.findall(r"^(?:"+label+r")[ \t]*[:\-]?[ \t]*(?:\n[ \t]*)?(ZAR|USD|US\$|R|\$|EUR|GBP)?[ \t]*([0-9][0-9, ]*\.\d{2})(?:[ \t]*(ZAR|USD|EUR|GBP))?[ \t]*$",text,re.I|re.M)
        if matches:
            pre, raw, post = matches[-1]
            try: val = str(Decimal(raw.replace(",","").replace(" ","")))
            except InvalidOperation: continue
            currency = (post or pre).upper()
            return val, {"R":"ZAR","US$":"USD"}.get(currency,currency)
    return "", ""

def region_for(text, currency, override=""):
    if override: return override
    sa = bool(re.search(r"\b(?:South Africa|ZAF|ZAR|SARS)\b|\b(?:VAT charged at|VAT at)\s+15%|\bPrivate Bag\b", text,re.I)) or currency=="ZAR"
    us = bool(re.search(r"\b(?:United States(?: of America)?|USA|USD)\b|\b(?:sales tax|state tax)\b",text,re.I)) or currency=="USD"
    return "SA" if sa and not us else "US" if us and not sa else ""

def parse_date(raw, region):
    if not raw: return ""
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}",raw): return date.fromisoformat(raw).isoformat()
        m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})",raw)
        if m:
            a,b,y = map(int,m.groups())
            if a <= 12 and b <= 12 and a!=b and not region: return ""
            day,month=(a,b) if a>12 or (region=="SA" and b<=12) else (b,a)
            return date(y,month,day).isoformat()
        for fmt in ("%d %b %Y","%d %B %Y","%b %d, %Y","%B %d, %Y","%b %d %Y","%B %d %Y"):
            try: return datetime.strptime(raw,fmt).date().isoformat()
            except ValueError: continue
    except ValueError: pass
    return ""

def date_for(text, region):
    for label in (r"invoice date|receipt date|transaction date|payment date|purchase date|statement date|issue date", r"date issued|date of issue",r"date"):
        raw=match(text,r"^[ \t]*(?:"+label+r")[ \t]*:?[ \t]*(?:\n[ \t]*)?("+DATE_PATTERN+r")\b")
        if raw:
            return parse_date(raw,region)
    return ""

def id_for(text, labels):
    result=match(text,r"^(?:"+labels+r")[ \t]*[.:#]?[ \t]*(?:\n[ \t]*)?([A-Z0-9][A-Z0-9./_-]{2,39})\b")
    return result if result and re.search(r"\d",result) else ""

def doc_type(text):
    # Use headings/labels first: don't equate a marketing mention with a tax record.
    for pattern, token in [
        (r"\bcredit note\b|\brefund receipt\b","CreditNote"),
        (r"\btax invoice\b","TaxInvoice"),
        (r"\b(?:invoice|invoice number)\b","Invoice"),
        (r"\breceipt\b","Receipt"),
        (r"\b(?:bank statement|account statement|statement period)\b","Statement"),
        (r"\bpayment confirmation\b|\bpayment received\b","PaymentConfirmation"),
        (r"\border confirmation\b","OrderConfirmation")]:
        if re.search(pattern,text,re.I): return token
    return ""

def product_for(text):
    gb = match(text,r"\biCloud\+?\s+(?:with\s+)?(\d+\s*(?:GB|TB))\b")
    if gb: return "iCloud" + re.sub(r"\s+","",gb).upper()
    return match(text,r"^(?:product|item|description|plan|subscription)[ \t]*:[ \t]*([^\n]{2,90})")

def payment_for(text):
    method=r"Visa|Mastercard|American Express|Amex|Discover|Debit Card|Credit Card|Checking|Savings|Bank Account|PayPal|ACH|EFT|Cash"
    m=re.search(r"\b("+method+r")\b[^\n\d]{0,30}(?:ending(?: in)?[ :]*|last[ :]*4[ :]*|[.*•xX]{2,}[ ]*)(\d{4})(?!\d)",text,re.I)
    if m:
        word=m.group(1)
        return {"american express":"Amex","mastercard":"Mastercard","visa":"Visa"}.get(word.lower(),word.title()),m.group(2)
    m=re.search(r"^(?:paid (?:by|with)|payment method)\s*[: ]\s*("+method+r")\b",text,re.I|re.M)
    return (m.group(1),"") if m else ("","")

def tax_year(region, iso):
    if not region or not iso: return ""
    d=date.fromisoformat(iso)
    if region=="US": return str(d.year)
    start=d.year if d.month>=3 else d.year-1
    return f"{start}-{start+1}"

def parse(text, sender="", region_override=""):
    s=clean(text)
    # Email sent date is provenance, not an invoice date. Remove message header lines before body extraction.
    has_mail_headers=bool(re.search(r"^(?:From|To|Subject|Sent):",s,re.I|re.M))
    body=re.sub(r"^(?:From|To|Subject|Sent|Date):[^\n]*$", "",s,flags=re.I|re.M) if has_mail_headers else s
    r=Record()
    r.total,r.currency=amount(body)
    r.region=region_for(body,r.currency,region_override)
    if r.currency=="$" and r.region=="US": r.currency="USD"
    r.company=company_name(s,sender)
    if not r.company or "@" in r.company: r.company=""
    r.invoice_date=date_for(body,r.region)
    r.tax_year=tax_year(r.region,r.invoice_date)
    r.doc_type=doc_type(body)
    r.document_no=id_for(body,r"document\s*(?:no\.?|number|#)|invoice\s*(?:no\.?|number|#)|receipt\s*(?:no\.?|number|#)")
    r.sequence_no=id_for(body,r"sequence\s*(?:no\.?|number|#)")
    r.order_id=id_for(body,r"order\s*(?:id|no\.?|number|#)")
    r.product=product_for(body)
    r.payment_method,r.last4=payment_for(body)
    if re.search(r"\biCloud\b|\bsoftware as a service\b|\bcloud subscription\b",body,re.I): r.category="SAAS"
    elif re.search(r"\bsubscription\b|\brenews\b",body,re.I): r.category="Subscription"
    elif r.doc_type: r.category="Financial"
    missing=[label for label,val in (("company",r.company),("invoice date",r.invoice_date),("region",r.region),("document type",r.doc_type)) if not val]
    r.note="Missing/ambiguous: "+", ".join(missing) if missing else ""
    return r

def pdf_text(data):
    from pypdf import PdfReader
    with io.BytesIO(data) as stream:
        pdf=PdfReader(stream)
        if pdf.is_encrypted and not pdf.decrypt(""): raise ValueError("Encrypted PDF")
        text="\n".join(page.extract_text() or "" for page in pdf.pages)
    if not text.strip(): raise ValueError("No selectable text; OCR/manual review required")
    return text

def extract_record(path, region_override=""):
    ext=path.suffix.lower()
    if ext==".pdf": return parse(pdf_text(path.read_bytes()),region_override=region_override)
    sender, body, attachments = "", "", []
    if ext==".eml":
        msg=BytesParser(policy=policy.default).parsebytes(path.read_bytes())
        sender=str(msg.get("From",""))
        part=msg.get_body(preferencelist=("plain","html"))
        if part:
            body=part.get_content()
            if part.get_content_type()=="text/html": body=html_text(body)
        attachments=[p.get_payload(decode=True) for p in msg.iter_attachments() if (p.get_filename() or "").lower().endswith(".pdf") or p.get_content_type()=="application/pdf"]
    elif ext==".msg":
        import extract_msg
        msg=extract_msg.openMsg(str(path))
        try:
            sender=msg.sender or ""
            body=msg.body or html_text(msg.htmlBody)
            for a in msg.attachments:
                name=getattr(a,"longFilename",None) or getattr(a,"shortFilename",None) or ""
                if name.lower().endswith(".pdf") and isinstance(a.data,bytes): attachments.append(a.data)
        finally: msg.close()
    else: raise ValueError("Unsupported extension")
    if len(attachments)>1:
        r=parse(body,sender,region_override)
        r.note="Multiple PDF attachments; manual review required"
        return r
    r=parse(body,sender,region_override)
    if attachments:
        try:
            a=parse(pdf_text(attachments[0]),sender,region_override)
            # An explicit invoice in the attachment may be more complete than the email.
            if a.document_no or a.sequence_no or a.invoice_date:
                if any(getattr(a,k) and getattr(r,k) and normalize(getattr(a,k))!=normalize(getattr(r,k)) for k in ("document_no","invoice_date","total","currency","region")):
                    r.note="Email body and attachment conflict; manual review"
                    return r
                for f in fields(Record):
                    if f.name!="note" and not getattr(a,f.name): setattr(a,f.name,getattr(r,f.name))
                a.tax_year=tax_year(a.region,a.invoice_date)
                a.note="" if all((a.company,a.region,a.invoice_date,a.doc_type)) else "Incomplete attachment metadata; review"
                return a
        except Exception:
            r.note="PDF attachment could not be read; review"
    return r

def same_invoice(a,b):
    # No duplicate based on missing fields, dates, company or order number alone.
    if a.note or b.note or not a.company or normalize(a.company)!=normalize(b.company): return False
    if not a.invoice_date or a.invoice_date!=b.invoice_date or a.region!=b.region: return False
    if not a.total or a.total!=b.total or not a.currency or a.currency!=b.currency: return False
    kinds={"Invoice","TaxInvoice","Receipt","PaymentConfirmation"}
    if a.doc_type!=b.doc_type and not {a.doc_type,b.doc_type}<=kinds: return False
    for k in ("document_no","sequence_no","order_id","last4"):
        x,y=getattr(a,k),getattr(b,k)
        if x and y and normalize(x)!=normalize(y): return False
    return any(getattr(a,k) and getattr(b,k) and normalize(getattr(a,k))==normalize(getattr(b,k)) for k in ("document_no","sequence_no")) or bool(a.order_id and b.order_id and normalize(a.order_id)==normalize(b.order_id) and a.product and normalize(a.product)==normalize(b.product) and a.last4 and a.last4==b.last4)

def file_hash(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def stem(r, old):
    if r.note: return safe(old,90)
    parts=[r.invoice_date,r.category,r.company,r.document_no,r.sequence_no,r.order_id,r.product,r.doc_type,
           r.payment_method+ r.last4]
    return "-".join(safe(p,45 if i==6 else 32,allow_id=i in (3,4,5)) for i,p in enumerate(parts) if p)[:175].rstrip(" .-")

def destination(out,r):
    if r.note: return out/"_Review"/("Unreadable-or-Ambiguous")
    return out/(r.region+" Tax")/r.tax_year/r.invoice_date[:7]/r.invoice_date/safe(r.company,40)

def unique(path, reserved):
    candidate=path; i=2
    while candidate.exists() or str(candidate).casefold() in reserved:
        candidate=path.with_name(f"{path.stem} ({i}){path.suffix}"); i+=1
    reserved.add(str(candidate).casefold())
    return candidate

def within(p,root):
    return p==root or root in p.parents

def scan(root):
    return sorted((p for p in root.rglob("*") if p.is_file() and not p.is_symlink() and p.suffix.lower() in EXTENSIONS), key=lambda x:(x.suffix.lower()!=".pdf",str(x).casefold()))

def copy_verified(src,dst,expected):
    dst.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive create prevents overwriting a file created after the plan.
    with src.open("rb") as f:
        with dst.open("xb") as g:
            try: shutil.copyfileobj(f,g)
            except BaseException: g.close(); dst.unlink(missing_ok=True); raise
    try:
        if file_hash(dst)!=expected or file_hash(src)!=expected: raise ValueError("File changed or copy verification failed")
    except BaseException:
        dst.unlink(missing_ok=True); raise

def make_plan(source,out,region_override=""):
    if within(out,source) or within(source,out): raise ValueError("Input/output must be separate, non-nested folders")
    reserved=set(); rows=[]; canonical=[]; exact={}; prior={}
    if out.exists():
        for log in out.glob("tax-sorter-*.csv"):
            try:
                with log.open(encoding="utf-8-sig",newline="") as f:
                    for old in csv.DictReader(f):
                        if old.get("result") in ("Verified copy","Verified move"):
                            prior[(old["source"],old["sha256"])]=Path(old["target"])
            except (OSError,KeyError,csv.Error): continue
    # Index prior canonical records; do not scan duplicate copies.
    if out.exists():
        for path in scan(out):
            if path.relative_to(out).parts[0] not in ("US Tax","SA Tax") or "(Duplicate)" in path.stem: continue
            try:
                r=extract_record(path,region_override); h=file_hash(path)
                entry=(path,r,h,path); canonical.append(entry); exact[h]=entry
            except Exception: continue
    for path in scan(source):
        try: h=file_hash(path)
        except Exception as e:
            rows.append(dict(source=path,target=None,record=Record(note=type(e).__name__+": file inaccessible"),hash="",status="ERROR",match="",extra=None)); continue
        previous=prior.get((str(path),h))
        if previous and within(previous.resolve(),out) and previous.is_file():
            try:
                if file_hash(previous)==h:
                    rows.append(dict(source=path,target=previous,record=Record(note="Already copied and verified"),hash=h,status="SKIP",match="",extra=None)); continue
            except OSError: pass
        try: r=extract_record(path,region_override)
        except Exception as e: r=Record(note=type(e).__name__+": unreadable or encrypted")
        found=exact.get(h)
        status="EXACT" if found else ""
        if not found:
            candidates=[e for e in canonical if same_invoice(r,e[1])]
            if len(candidates)==1: found=candidates[0]; status="MATCH"
            elif len(candidates)>1: r.note="Multiple matching invoices; manual review"
        extra=None; matched=""
        if found:
            original,base_rec,base_hash,base_target=found
            matched=str(base_target)
            base=stem(base_rec,original.stem)
            if status=="EXACT" and path.suffix.lower()==".pdf" and original.suffix.lower()==".pdf":
                folder=base_target.parent
            else:
                group=hashlib.sha256((str(base_target)).encode()).hexdigest()[:12]
                folder=out/"_Duplicates"/group
                # Cross-format review holds both evidence forms; primary canonical remains filed.
                if path.suffix.lower()!=original.suffix.lower():
                    extra_target=folder/(base+" (Duplicate)"+original.suffix.lower())
                    if not extra_target.exists() and str(extra_target).casefold() not in reserved:
                        reserved.add(str(extra_target).casefold())
                        extra=(original,base_target,extra_target,base_hash)
            target=unique(folder/(base+" (Duplicate)"+path.suffix.lower()),reserved)
        else:
            status="REVIEW" if r.note else "FILE"
            target=unique(destination(out,r)/(stem(r,path.stem)+path.suffix.lower()),reserved)
            entry=(path,r,h,target)
            exact[h]=entry
            if not r.note: canonical.append(entry)
        rows.append(dict(source=path,target=target,record=r,hash=h,status=status,match=matched,extra=extra))
    return rows

def log_rows(out, rows):
    out.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path=out/f"tax-sorter-{stamp}.csv"
    with path.open("x",encoding="utf-8-sig",newline="") as f:
        names=["source","target","status","match","sha256","result"]+[x.name for x in fields(Record)]
        writer=csv.DictWriter(f,fieldnames=names); writer.writeheader()
        for row in rows:
            values=dict(source=str(row["source"]),target=str(row["target"] or ""),status=row["status"],match=row["match"],sha256=row["hash"],result=row.get("result","Planned"),**asdict(row["record"]))
            # Prevent spreadsheet formulas and full account/card number exposure in fields.
            values={k: (("'" if isinstance(v,str) and v[:1] in ("=","+","-","@") else "")+MASK.sub("Redacted",v)) if isinstance(v,str) and k not in {"sha256","source","target","match","document_no","sequence_no","order_id"} else v for k,v in values.items()}
            writer.writerow(values)
    return path

def run(source,out,mode="preview",region_override="",keep_log=True):
    source=Path(source).resolve(); out=Path(out).resolve()
    if not source.is_dir(): raise ValueError("Input directory does not exist")
    if mode not in {"preview","copy","move"}: raise ValueError("Invalid mode")
    rows=make_plan(source,out,region_override)
    for row in rows:
        print(f"{row['status']:7} {row['source'].name} -> {row['target'] or 'not processed'}")
        if mode=="preview" or not row["target"] or row["status"]=="SKIP": continue
        try:
            # Preserve primary and duplicate evidence, never auto-delete exact matches.
            copy_verified(row["source"],row["target"],row["hash"])
            if row["extra"]:
                original,base_target,extra_target,h=row["extra"]
                ref=original if original.exists() else base_target
                copy_verified(ref,extra_target,h)
            if mode=="move":
                if file_hash(row["source"])!=row["hash"]: raise ValueError("Source changed")
                row["source"].unlink()
            row["result"]="Verified "+("move" if mode=="move" else "copy")
        except Exception as e:
            row["result"]="ERROR: "+type(e).__name__+"; source retained if possible"
            print(row["result"])
    if keep_log: print("Audit:",log_rows(out,rows))
    counts={s:sum(r["status"]==s for r in rows) for s in ("FILE","EXACT","MATCH","REVIEW","SKIP","ERROR")}
    print("Summary:",counts)
    return rows

def choose_path(label):
    return Path(input(label+": ").strip().strip('"')).expanduser()

def main():
    p=argparse.ArgumentParser(description="dXine Tax Document Sorter "+VERSION)
    p.add_argument("--input",type=Path); p.add_argument("--output",type=Path)
    p.add_argument("--mode",choices=["preview","copy","move"])
    p.add_argument("--region",choices=["SA","US"],help="Override only for a known single-jurisdiction batch")
    a=p.parse_args()
    try:
        source=a.input or choose_path("Input folder")
        out=a.output or choose_path("Output folder")
        mode=a.mode or (input("Mode [preview/copy/move] (preview): ").strip().lower() or "preview")
        if mode=="move" and input("Move source files only after verified copying. Type MOVE to confirm: ")!="MOVE":
            print("Cancelled"); return 1
        rows=run(source,out,mode,a.region or "")
        return 1 if any(r["status"]=="ERROR" or r.get("result","").startswith("ERROR") for r in rows) else 0
    except (ValueError,OSError,KeyboardInterrupt,EOFError) as e:
        print("Stopped:",e,file=sys.stderr); return 1

if __name__=="__main__": raise SystemExit(main())
