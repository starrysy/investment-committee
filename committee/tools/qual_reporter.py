"""Qualitative report builder — structured from yfinance + SEC EDGAR data."""
from __future__ import annotations

import re
from datetime import date

from committee.evidence import EvidenceBundle
from committee.market_metadata import resolve_market_metadata
from committee.tools.fundamentals import QualDataFetcher, QualEvidenceBundle
from committee.tools.quant_reporter import _section, _sub, _table  # reuse formatting helpers


def _fmt_pay(v) -> str:
    if v is None:
        return "N/A"
    try:
        return f"${int(v):,}"
    except Exception:
        return str(v)


def _fmt_shares(v) -> str:
    if v is None:
        return "N/A"
    try:
        n = float(v)
        if n >= 1e9:
            return f"{n/1e9:.2f}B"
        if n >= 1e6:
            return f"{n/1e6:.1f}M"
        if n >= 1e3:
            return f"{n/1e3:.0f}K"
        return str(int(n))
    except Exception:
        return str(v)


def _clean(text: str, max_words: int = 300) -> str:
    """Strip excess whitespace and truncate to max_words."""
    text = re.sub(r"\s+", " ", text).strip()
    words = text.split()
    if len(words) > max_words:
        text = " ".join(words[:max_words]) + " …"
    return text


class QualReporter:
    def __init__(self, ticker: str, source: QualDataFetcher | QualEvidenceBundle):
        self.ticker = ticker.upper()
        if isinstance(source, QualEvidenceBundle):
            self.qual_bundle = source
            self.bundle = source.to_evidence_bundle(self.ticker)
        elif isinstance(source, EvidenceBundle):
            self.bundle = source
        else:
            print("  [qual] building evidence bundle…")
            self.bundle = source.build_evidence_bundle()

        self.market = resolve_market_metadata(
            self.ticker,
            {
                "exchange": getattr(self.bundle.asset, "exchange", ""),
                "country": getattr(self.bundle.asset, "country", ""),
                "currency": getattr(self.bundle.asset, "currency", ""),
                "financialCurrency": getattr(self.bundle.asset, "currency", ""),
                "quoteType": "ETF" if str(getattr(self.bundle.asset, "asset_type", "")).lower() == "etf" else "EQUITY",
            },
        )

        if hasattr(self, "qual_bundle"):
            self.company = self.qual_bundle.company
            self.mgmt = self.qual_bundle.management
            self.holders = self.qual_bundle.holders
            self.news = self.qual_bundle.news
            self.filings = self.qual_bundle.filing_metadata
            self.source_links = self.qual_bundle.source_links
            self.sections = self.qual_bundle.extracted_sections
            self.diagnostics = self.qual_bundle.extraction_diagnostics
            self.quality_scores = self.qual_bundle.evidence_quality_scores
            self.market_template = self.market.market_template
        elif hasattr(self.bundle, "company"):
            self.company = self.bundle.company
            self.mgmt = self.bundle.management
            self.holders = self.bundle.holders
            self.news = self.bundle.news
            self.filings = self.bundle.filing_metadata
            self.source_links = self.bundle.source_links
            self.sections = self.bundle.extracted_sections
            self.diagnostics = self.bundle.extraction_diagnostics
            self.quality_scores = self.bundle.evidence_quality_scores
            self.market_template = self.market.market_template
        else:
            asset = self.bundle.asset
            self.company = {
                "name": asset.display_name or self.ticker,
                "description": "",
                "sector": asset.sector,
                "industry": asset.industry,
                "country": asset.country,
                "website": "",
                "employees": None,
            }
            self.mgmt = []
            self.holders = {"insider_pct": None, "inst_pct": None, "institutional": []}
            self.news = []
            self.filings = {}
            self.source_links = {}
            self.sections = {}
            self.diagnostics = {}
            self.quality_scores = {}
            self.market_template = self.market.market_template

    def build(self) -> str:
        """Render the full qualitative report (delegates to the render layer)."""
        return QualReportRenderer(self).build()


class QualReportRenderer:
    """Markdown rendering for a QualReporter.

    Holds the compute object and forwards unknown attributes (the data the
    __init__ prepared) to it, so the section methods read self.<attr> as before.
    """

    def __init__(self, reporter: "QualReporter"):
        self._r = reporter

    def __getattr__(self, name: str):
        return getattr(self._r, name)

    def _header(self) -> str:
        c = self.company
        meta_parts = [c["sector"], c["industry"], c["country"]]
        meta = " · ".join(p for p in meta_parts if p)
        emp = f"{c['employees']:,}" if c.get("employees") else "N/A"
        asset_template = ""
        if self.market.market_template in {"uk_bank", "uk_stock"}:
            template_label = "UK bank" if self.market.market_template == "uk_bank" else "UK stock"
            asset_template = f"\n**Asset template:** {template_label} (`{self.market.market_template}`)\n"
        return (
            f"# {self.ticker} — Qualitative Analysis Report\n\n"
            f"> *{c['name']}{(' | ' + meta) if meta else ''}*\n\n"
            f"{self.market.metadata_line()}\n\n"
            f"{asset_template}"
            f"**Employees:** {emp}"
            + (f" &nbsp;·&nbsp; **Website:** {c['website']}" if c.get("website") else "")
            + f" &nbsp;·&nbsp; **Generated:** {date.today()}\n"
        )

    def _overview(self) -> str:
        desc = self.company.get("description", "")
        if not desc:
            if (self.market.has_template("uk_bank") or self.market.has_template("uk_stock")) and self.sections.get("annual_report", {}).get("business"):
                desc = _clean(self.sections["annual_report"]["business"], max_words=250)
            elif self.market.has_template("adr") and self.sections.get("20-F", {}).get("business"):
                desc = _clean(self.sections["20-F"]["business"], max_words=250)
            elif self.sections.get("10-K", {}).get("business"):
                desc = _clean(self.sections["10-K"]["business"], max_words=250)
        else:
            desc = _clean(desc, max_words=250)
        return _section("1", "Company Overview", desc or "_No description available._")

    def _business_model(self) -> str:
        if self.market.has_template("uk_bank") or self.market.has_template("uk_stock"):
            annual = self.sections.get("annual_report", {})
            results = self.sections.get("results", {})
            parts = []
            if annual.get("business"):
                parts.append(_sub("Annual Report / Business Model", _clean(annual["business"], max_words=350)))
            if annual.get("mda"):
                parts.append(_sub("Annual Report / Financial Review", _clean(annual["mda"], max_words=260)))
            if results.get("highlights"):
                parts.append(_sub("Latest Results / Highlights", _clean(results["highlights"], max_words=220)))
            if not parts:
                return _section("2", "Products & Business Model", "_UK disclosures were not extracted from the annual report / results pages._")
            return _section("2", "Products & Business Model", "\n\n".join(parts))

        if self.market.has_template("adr"):
            f20 = self.sections.get("20-F", {})
            k6 = self.sections.get("6-K", {})
            parts = []
            if f20.get("business"):
                filed = self.filings.get("20-F", {}).get("filed_date", "")
                note = f"\n\n*Source: SEC EDGAR 20-F Item 4, filed {filed}.*" if filed else ""
                parts.append(_sub("20-F / Business Overview", _clean(f20["business"], max_words=350) + note))
            if k6.get("highlights"):
                filed = self.filings.get("6-K", {}).get("filed_date", "")
                note = f"\n\n*Source: SEC EDGAR 6-K filed {filed}.*" if filed else ""
                parts.append(_sub("6-K / Latest Results Highlights", _clean(k6["highlights"], max_words=220) + note))
            if not parts:
                return _section("2", "Products & Business Model", "_20-F Item 4 not extracted; see company overview._")
            return _section("2", "Products & Business Model", "\n\n".join(parts))

        sec_text = self.sections.get("10-K", {}).get("business", "")
        if not sec_text:
            return _section(
                "2",
                "Products & Business Model",
                "_EDGAR 10-K Item 1 Business section was not extracted; company overview below is based on the yfinance profile._",
            )
        body = _clean(sec_text, max_words=350)
        filed = self.filings.get("10-K", {}).get("filed_date", "")
        note = f"\n\n*Source: SEC EDGAR 10-K filed {filed}*" if filed else ""
        return _section("2", "Products & Business Model", body + note)

    def _sec_filing_coverage(self) -> str:
        if self.market.has_template("uk_bank") or self.market.has_template("uk_stock"):
            rows = []
            for key in ("annual_report", "results", "pillar3", "rns"):
                meta = self.filings.get(key, {})
                rows.append([
                    key.replace("_", " ").title(),
                    meta.get("available", False),
                    meta.get("filed_date", "N/A") or "N/A",
                    meta.get("filing_url", "N/A") or "N/A",
                ])
            body = _table(["Document", "Available", "Date", "Source"], rows)
            links = []
            for key in ("annual_report", "results", "pillar3", "rns"):
                url = self.source_links.get(key, "")
                if url:
                    meta = self.filings.get(key, {})
                    links.append(f"- **{key.replace('_', ' ').title()}:** {url}" + (f" (dated {meta.get('filed_date', '')})" if meta.get("filed_date") else ""))
            if links:
                body += "\n\n" + _sub("Source Links", "\n".join(links))
            return _section(
                "2a",
                "Regulatory Coverage",
                body,
            )
        if self.market.has_template("adr"):
            rows = []
            for form in ("20-F", "6-K"):
                meta = self.filings.get(form, {})
                rows.append([form, meta.get("available", False), meta.get("filed_date", "N/A") or "N/A", meta.get("accession_dash", "N/A") or "N/A"])
            body = _table(["Form", "Available", "Filed Date", "Accession"], rows)
            links = []
            for form in ("20-F", "6-K"):
                url = self.source_links.get(form, "")
                if url:
                    filed = self.filings.get(form, {}).get("filed_date", "")
                    links.append(f"- **{form}:** {url}" + (f" (filed {filed})" if filed else ""))
            if links:
                body += "\n\n" + _sub("Source Links", "\n".join(links))
            return _section("2a", "SEC Filing Coverage (Foreign Issuer)", body)

        rows = []
        for form in ("10-K", "10-Q", "8-K"):
            meta = self.filings.get(form, {})
            rows.append([
                form,
                meta.get("available", False),
                meta.get("filed_date", "N/A") or "N/A",
                meta.get("accession_dash", "N/A") or "N/A",
            ])

        body = _table(["Form", "Available", "Filed Date", "Accession"], rows)
        links = []
        for form in ("10-K", "10-Q", "8-K"):
            url = self.source_links.get(form, "")
            if url:
                filed = self.filings.get(form, {}).get("filed_date", "")
                links.append(f"- **{form}:** {url}" + (f" (filed {filed})" if filed else ""))
        if links:
            body += "\n\n" + _sub("Source Links", "\n".join(links))
        return _section("2a", "SEC Filing Coverage", body)

    def _sec_section_status(self) -> str:
        if self.market.has_template("uk_bank") or self.market.has_template("uk_stock"):
            rows = []
            for doc, diag in self.diagnostics.items():
                for section_name, section_diag in diag.items():
                    if section_name == "document":
                        continue
                    rows.append([
                        doc.replace("_", " ").title(),
                        section_diag.get("section", section_name),
                        section_diag.get("status", "missing"),
                        section_diag.get("chars", 0),
                    ])
            if not rows:
                return _section("2b", "Regulatory Section Extraction Status", "_No UK disclosure extraction diagnostics available._")
            return _section("2b", "Regulatory Section Extraction Status", _table(["Document", "Section", "Status", "Chars"], rows))
        if self.market.has_template("adr"):
            rows = []
            for form in ("20-F", "6-K"):
                for section_name, diag in self.diagnostics.get(form, {}).items():
                    rows.append([form, diag.get("section", section_name), diag.get("status", "missing"), diag.get("chars", 0)])
            if not rows:
                return _section("2b", "SEC Section Extraction Status", "_No ADR filing extraction diagnostics available._")
            return _section("2b", "SEC Section Extraction Status", _table(["Form", "Section", "Status", "Chars"], rows))

        rows = []
        for form in ("10-K", "10-Q", "8-K"):
            for section_name, diag in self.diagnostics.get(form, {}).items():
                rows.append([
                    form,
                    diag.get("section", section_name),
                    diag.get("status", "missing"),
                    diag.get("chars", 0),
                ])

        if not rows:
            return _section("2b", "SEC Section Extraction Status", "_No SEC extraction diagnostics available._")

        body = _table(["Form", "Section", "Status", "Chars"], rows)
        return _section("2b", "SEC Section Extraction Status", body)

    def _management(self) -> str:
        parts = []

        if self.mgmt:
            rows = []
            for o in self.mgmt:
                age = str(o["age"]) if o.get("age") else "N/A"
                pay = _fmt_pay(o.get("pay"))
                rows.append([o["name"], o["title"], age, pay])
            parts.append(_sub("Executive Team", _table(["Name", "Title", "Age", "Total Pay"], rows)))
        else:
            parts.append("_Officer data not available._")

        h = self.holders
        ownership_rows = [
            ["% held by insiders",      f"{h['insider_pct']:.2%}" if h.get("insider_pct") is not None else "N/A"],
            ["% held by institutions",  f"{h['inst_pct']:.2%}"   if h.get("inst_pct")    is not None else "N/A"],
        ]
        parts.append(_sub("Ownership Summary", _table(["Category", "% Held"], ownership_rows)))

        if h.get("institutional"):
            inst_rows = [
                [d["name"], _fmt_shares(d["shares"]), f"{float(d['pct']):.2%}" if d.get("pct") is not None else "N/A", d["quarter"]]
                for d in h["institutional"]
            ]
            parts.append(_sub(
                "Top Institutional Holders",
                _table(["Institution", "Shares", "% Out", "Quarter"], inst_rows)
            ))

        return _section("3", "Management & Governance", "\n\n".join(parts))

    def _risk_factors(self) -> str:
        if self.market.has_template("uk_bank") or self.market.has_template("uk_stock"):
            annual = self.sections.get("annual_report", {})
            pillar3 = self.sections.get("pillar3", {})
            results = self.sections.get("results", {})
            parts = []
            if annual.get("risk_factors"):
                parts.append(_sub("Annual Report Risks", _clean(annual["risk_factors"], max_words=300)))
            if pillar3.get("risk"):
                parts.append(_sub("Pillar 3 Risk Profile", _clean(pillar3["risk"], max_words=240)))
            if results.get("capital"):
                parts.append(_sub("Latest Results / Capital", _clean(results["capital"], max_words=200)))
            if not parts:
                return _section("4", "Key Risk Factors", "_No UK risk disclosures were extracted._")
            return _section("4", "Key Risk Factors", "\n\n".join(parts))

        if self.market.has_template("adr"):
            risk = self.sections.get("20-F", {}).get("risk_factors", "")
            if not risk:
                return _section("4", "Key Risk Factors", "_No risk factors extracted from 20-F filing._")
            filed = self.filings.get("20-F", {}).get("filed_date", "")
            note = f"\n\n*Source: SEC EDGAR 20-F Item 3D Risk Factors, filed {filed}.*" if filed else ""
            return _section("4", "Key Risk Factors", _sub("20-F Risk Factors", _clean(risk, max_words=260) + note))

        k10 = self.sections.get("10-K", {})
        q10 = self.sections.get("10-Q", {})
        k_risk = k10.get("risk_factors", "")
        q_risk = q10.get("risk_update", "")

        if not k_risk and not q_risk:
            return _section("4", "Key Risk Factors", "_No risk factors extracted from SEC filings._")

        parts = []
        if k_risk:
            filed = self.filings.get("10-K", {}).get("filed_date", "")
            note = f"\n\n*Source: SEC EDGAR 10-K Risk Factors section, filed {filed}.*" if filed else ""
            parts.append(_sub("10-K Risk Factors", _clean(k_risk, max_words=260) + note))
        if q_risk:
            filed = self.filings.get("10-Q", {}).get("filed_date", "")
            note = f"\n\n*Source: SEC EDGAR 10-Q Part II Item 1A, filed {filed}.*" if filed else ""
            parts.append(_sub("10-Q Risk Update", _clean(q_risk, max_words=220) + note))
        return _section("4", "Key Risk Factors", "\n\n".join(parts))

    def _mda(self) -> str:
        if self.market.has_template("uk_bank") or self.market.has_template("uk_stock"):
            annual = self.sections.get("annual_report", {})
            results = self.sections.get("results", {})
            pillar3 = self.sections.get("pillar3", {})
            parts = []
            if annual.get("mda"):
                parts.append(_sub("Annual Report / Financial Review", _clean(annual["mda"], max_words=300)))
            if results.get("highlights"):
                parts.append(_sub("Latest Results / Performance", _clean(results["highlights"], max_words=260)))
            if pillar3.get("capital"):
                parts.append(_sub("Pillar 3 / Capital", _clean(pillar3["capital"], max_words=200)))
            if pillar3.get("liquidity"):
                parts.append(_sub("Pillar 3 / Liquidity", _clean(pillar3["liquidity"], max_words=200)))
            if not parts:
                return _section("5", "MD&A", "_No UK financial review or Pillar 3 excerpts were extracted._")
            return _section("5", "MD&A", "\n\n".join(parts))

        if self.market.has_template("adr"):
            f20_mda = self.sections.get("20-F", {}).get("mda", "")
            k6_disc = self.sections.get("6-K", {}).get("disclosure", "")
            k6_high = self.sections.get("6-K", {}).get("highlights", "")
            if not f20_mda and not k6_disc:
                return _section("5", "MD&A", "_MD&A not extracted from 20-F or 6-K filings._")
            parts = []
            if f20_mda:
                filed = self.filings.get("20-F", {}).get("filed_date", "")
                note = f"\n\n*Source: SEC EDGAR 20-F Item 5, filed {filed}.*" if filed else ""
                parts.append(_sub("20-F MD&A", _clean(f20_mda, max_words=300) + note))
            if k6_disc:
                filed = self.filings.get("6-K", {}).get("filed_date", "")
                note = f"\n\n*Source: SEC EDGAR 6-K Results Disclosure, filed {filed}.*" if filed else ""
                parts.append(_sub("6-K Results Disclosure", _clean(k6_disc, max_words=240) + note))
            if k6_high:
                parts.append(_sub("6-K Financial Highlights", _clean(k6_high, max_words=200)))
            return _section("5", "MD&A", "\n\n".join(parts))

        k_mda = self.sections.get("10-K", {}).get("mda", "")
        q_mda = self.sections.get("10-Q", {}).get("mda", "")
        if not k_mda and not q_mda:
            return _section("5", "MD&A", "_MD&A section not available._")

        parts = []
        if k_mda:
            filed = self.filings.get("10-K", {}).get("filed_date", "")
            note = f"\n\n*Source: SEC EDGAR 10-K Item 7 (MD&A), filed {filed}.*" if filed else ""
            parts.append(_sub("10-K MD&A", _clean(k_mda, max_words=300) + note))
        if q_mda:
            filed = self.filings.get("10-Q", {}).get("filed_date", "")
            note = f"\n\n*Source: SEC EDGAR 10-Q Item 2 (MD&A), filed {filed}.*" if filed else ""
            parts.append(_sub("10-Q MD&A", _clean(q_mda, max_words=240) + note))
        return _section("5", "MD&A", "\n\n".join(parts))

    def _news(self) -> str:
        if not self.news:
            return _section("6", "Recent News & Sentiment", "_No news data available._")

        pos = sum(1 for n in self.news if n["sentiment"] == "Positive")
        neg = sum(1 for n in self.news if n["sentiment"] == "Negative")
        neu = len(self.news) - pos - neg
        total = len(self.news)
        overall_score = sum(n["sentiment_score"] for n in self.news)
        overall = "Positive" if overall_score > 1 else ("Negative" if overall_score < -1 else "Neutral")

        sentiment_summary = (
            f"**Overall news sentiment:** {overall} "
            f"({pos} positive · {neu} neutral · {neg} negative across {total} headlines)"
        )

        rows = [
            [
                n.get("date", ""),
                n["title"][:80] + ("…" if len(n["title"]) > 80 else ""),
                n["publisher"],
                n["sentiment"],
            ]
            for n in self.news
        ]
        body = (
            sentiment_summary
            + "\n\n"
            + _table(["Date", "Headline", "Source", "Sentiment"], rows)
        )
        return _section("6", "Recent News & Developments", body)

    def _evidence_quality_audit(self) -> str:
        rows = []
        for form, score in self.quality_scores.items():
            if form == "overall":
                continue
            rows.append([
                form,
                score.get("coverage_pct", 0),
                score.get("present_sections", 0),
                score.get("expected_sections", 0),
            ])

        if not rows:
            return _section("7", "Evidence Quality Audit", "_No evidence quality scores available._")

        body = _table(["Form", "Coverage %", "Present", "Expected"], rows)
        overall = self.quality_scores.get("overall", {}).get("coverage_pct", 0)
        body += f"\n\n**Overall coverage:** {overall:.1f}%"
        return _section("7", "Evidence Quality Audit", body)

    def _qualitative_summary(self) -> str:
        signals: list[tuple[str, str, str]] = []

        if self.market.has_template("uk_bank") or self.market.has_template("uk_stock"):
            annual_present = bool(self.filings.get("annual_report", {}).get("available"))
            results_present = bool(self.filings.get("results", {}).get("available"))
            pillar3_present = bool(self.filings.get("pillar3", {}).get("available"))
            rns_present = bool(self.filings.get("rns", {}).get("available"))

            signals.append(("Annual Report", "Available" if annual_present else "Unavailable", "UK annual report and accounts" if annual_present else "Annual report not extracted"))
            signals.append(("Latest Results", "Available" if results_present else "Unavailable", "Latest results / RNS announcement" if results_present else "Results disclosure not extracted"))
            signals.append(("Pillar 3", "Available" if pillar3_present else "Unavailable", "Pillar 3 capital disclosure" if pillar3_present else "Pillar 3 not extracted"))
            signals.append(("RNS / Announcement", "Available" if rns_present else "Unavailable", "Latest announcement / RNS" if rns_present else "RNS not extracted"))

            bank_items = [
                ("RoTE / ROE", ["rote", "return on equity"]),
                ("CET1 ratio", ["cet1", "common equity tier 1"]),
                ("P/TBV", ["ptbv", "tangible book"]),
                ("Net interest margin", ["nim", "net interest margin"]),
                ("Cost-income ratio", ["cost:income", "cost income", "cost-income"]),
                ("Impairment charge / provisions", ["impairment", "loan loss", "provision"]),
                ("Capital return", ["dividend", "buyback", "capital return"]),
            ]
            for label, needles in bank_items:
                matched = any(any(needle in str(item.value).lower() for needle in needles) for item in self.bundle.qual.values()) or any(
                    any(needle in str(item.value).lower() for needle in needles) for item in self.bundle.sec.values()
                )
                signals.append((label, "Available" if matched else "Missing", label if matched else f"{label} not extracted from primary UK disclosures"))

            signal_table = _table(["Factor", "Reading", "Note"], [[s[0], s[1], s[2]] for s in signals])
            bulls = [f"**{factor}:** {note}" for factor, reading, note in signals if reading == "Available"]
            bears = [f"**{factor}:** {note}" for factor, reading, note in signals if reading == "Unavailable" or reading == "Missing"]
            bull_md = "\n".join(f"- {b}" for b in bulls) or "- No strong qualitative positives identified."
            bear_md = "\n".join(f"- {b}" for b in bears) or "- No strong qualitative negatives identified."
            body = (
                _sub("Qualitative Signal Scorecard", signal_table)
                + f"\n\n### Qualitative Strengths\n\n{bull_md}"
                + f"\n\n### Qualitative Concerns\n\n{bear_md}"
            )
            return _section("7", "Qualitative Summary", body)

        ins = self.holders.get("insider_pct")
        if ins is not None:
            ins_f = float(ins) if not isinstance(ins, float) else ins
            if ins_f > 0.10:
                signals.append(("Insider Ownership", "High", f"{ins_f:.1%} — strong management alignment"))
            elif ins_f > 0.02:
                signals.append(("Insider Ownership", "Moderate", f"{ins_f:.1%} — reasonable skin in the game"))
            else:
                signals.append(("Insider Ownership", "Low", f"{ins_f:.1%} — limited insider stake"))

        inst = self.holders.get("inst_pct")
        if inst is not None:
            inst_f = float(inst) if not isinstance(inst, float) else inst
            if inst_f > 0.70:
                signals.append(("Institutional Ownership", "High", f"{inst_f:.1%} — strong smart-money conviction"))
            elif inst_f > 0.40:
                signals.append(("Institutional Ownership", "Moderate", f"{inst_f:.1%}"))
            else:
                signals.append(("Institutional Ownership", "Low", f"{inst_f:.1%} — limited institutional interest"))

        if self.news:
            pos = sum(1 for n in self.news if n["sentiment"] == "Positive")
            neg = sum(1 for n in self.news if n["sentiment"] == "Negative")
            total_scored = pos + neg
            note = f"{pos} positive · {neg} negative out of {len(self.news)} headlines"
            if total_scored == 0:
                signals.append(("News Sentiment", "Neutral", note))
            elif pos / total_scored > 0.6:
                signals.append(("News Sentiment", "Positive", note))
            elif neg / total_scored > 0.6:
                signals.append(("News Sentiment", "Negative", note))
            else:
                signals.append(("News Sentiment", "Mixed", note))

        if self.market.has_template("adr"):
            business_present = bool(self.sections.get("20-F", {}).get("business"))
            risk_present = bool(self.sections.get("20-F", {}).get("risk_factors"))
            mda_present = bool(self.sections.get("20-F", {}).get("mda"))
            disc_present = any(bool(t) for t in self.sections.get("6-K", {}).values())
            sec_present = sum(1 for p in (business_present, risk_present, mda_present) if p)
            if sec_present > 0:
                sec_read = "Complete" if sec_present == 3 else ("Sufficient" if sec_present == 2 else "Partial")
                signals.append(("20-F Section Coverage", sec_read, f"{sec_present}/3 required sections extracted"))
            if disc_present:
                signals.append(("6-K Update", "Available", "Latest 6-K disclosure extracted"))
        elif not (self.market.has_template("uk_bank") or self.market.has_template("uk_stock")):
            business_present = bool(self.sections.get("10-K", {}).get("business"))
            risk_10k_present = bool(self.sections.get("10-K", {}).get("risk_factors"))
            risk_10q_present = bool(self.sections.get("10-Q", {}).get("risk_update"))
            mda_10k_present = bool(self.sections.get("10-K", {}).get("mda"))
            mda_10q_present = bool(self.sections.get("10-Q", {}).get("mda"))
            update_8k_present = any(bool(text) for text in self.sections.get("8-K", {}).values())

            sec_section_total = 5
            sec_section_present = sum(
                1
                for present in (
                    business_present,
                    risk_10k_present,
                    mda_10k_present,
                    risk_10q_present,
                    mda_10q_present,
                )
                if present
            )
            if update_8k_present:
                signals.append(("8-K Update", "Available", "Latest 8-K update disclosure extracted"))
            if sec_section_present > 0:
                if sec_section_present == 5:
                    sec_read = "Complete"
                elif sec_section_present >= 4:
                    sec_read = "Sufficient"
                else:
                    sec_read = "Partial"
                signals.append(
                    (
                        "SEC Section Coverage",
                        sec_read,
                        f"{sec_section_present}/{sec_section_total} required sections extracted",
                    )
                )

            if business_present or risk_10k_present or risk_10q_present or mda_10k_present or mda_10q_present:
                business_read = "Complete" if business_present else "Missing"
                risk_read = "Complete" if (risk_10k_present and risk_10q_present) else ("Partial" if (risk_10k_present or risk_10q_present) else "Missing")
                mda_read = "Complete" if (mda_10k_present and mda_10q_present) else ("Partial" if (mda_10k_present or mda_10q_present) else "Missing")
                signals.append(("SEC Business Coverage", business_read, "10-K Item 1" if business_present else "Not extracted from SEC filing"))
                signals.append(("SEC Risk Coverage", risk_read, f"10-K Item 1A: {'yes' if risk_10k_present else 'no'}; 10-Q Item 1A: {'yes' if risk_10q_present else 'no'}"))
                signals.append(("SEC MD&A Coverage", mda_read, f"10-K Item 7: {'yes' if mda_10k_present else 'no'}; 10-Q Item 2: {'yes' if mda_10q_present else 'no'}"))
            if update_8k_present:
                signals.append(("SEC 8-K Coverage", "Available", "Latest 8-K filing items extracted"))
        else:
            signals.append(("Regulatory Frame", "UK Listed", "Use annual report / interim report / RNS / prudential disclosures as the primary evidence set"))

        n_officers = len(self.mgmt)
        if n_officers >= 8:
            signals.append(("Management Depth", "Strong", f"{n_officers} named executives disclosed"))
        elif n_officers >= 3:
            signals.append(("Management Depth", "Adequate", f"{n_officers} named executives"))
        elif n_officers > 0:
            signals.append(("Management Depth", "Limited", f"Only {n_officers} executive(s) disclosed"))

        if self.market.has_template("adr"):
            filed_20f = self.filings.get("20-F", {}).get("filed_date", "")
            if filed_20f:
                signals.append(("20-F Filing", "Available", f"Latest annual report filed {filed_20f}"))
            elif not self.filings.get("20-F", {}).get("available", False):
                signals.append(("20-F Filing", "Unavailable", "No 20-F filing available"))
            filed_6k = self.filings.get("6-K", {}).get("filed_date", "")
            if filed_6k:
                signals.append(("6-K Filing", "Available", f"Latest interim report filed {filed_6k}"))
            elif not self.filings.get("6-K", {}).get("available", False):
                signals.append(("6-K Filing", "Unavailable", "No 6-K filing available"))
        elif not (self.market.has_template("uk_bank") or self.market.has_template("uk_stock")):
            filed = self.filings.get("10-K", {}).get("filed_date", "")
            if filed:
                signals.append(("10-K Filing", "Available", f"Latest annual report filed {filed}"))
            elif not self.filings.get("10-K", {}).get("available", False):
                signals.append(("10-K Filing", "Unavailable", "No 10-K filing available"))
            filed_8k = self.filings.get("8-K", {}).get("filed_date", "")
            if filed_8k:
                signals.append(("8-K Filing", "Available", f"Latest current report filed {filed_8k}"))
            elif not self.filings.get("8-K", {}).get("available", False):
                signals.append(("8-K Filing", "Unavailable", "No 8-K filing available"))

        signal_table = _table(["Factor", "Reading", "Note"],
                               [[s[0], s[1], s[2]] for s in signals])

        bulls, bears = [], []
        for factor, reading, note in signals:
            if reading in ("High", "Strong", "Positive", "Available", "Complete", "Sufficient"):
                bulls.append(f"**{factor}:** {note}")
            elif reading in ("Low", "Negative", "Elevated", "Unavailable", "Partial", "Missing"):
                bears.append(f"**{factor}:** {note}")

        bull_md = "\n".join(f"- {b}" for b in bulls) or "- No strong qualitative positives identified."
        bear_md = "\n".join(f"- {b}" for b in bears) or "- No strong qualitative negatives identified."

        body = (
            _sub("Qualitative Signal Scorecard", signal_table)
            + f"\n\n### Qualitative Strengths\n\n{bull_md}"
            + f"\n\n### Qualitative Concerns\n\n{bear_md}"
        )
        return _section("7", "Qualitative Summary", body)

    def build(self) -> str:
        sections = [
            self._header(),
            self._overview(),
            self._business_model(),
            self._sec_filing_coverage(),
            self._sec_section_status(),
            self._management(),
            self._risk_factors(),
            self._mda(),
            self._news(),
            self._evidence_quality_audit(),
            self._qualitative_summary(),
        ]
        return "\n\n---\n\n".join(s.strip() for s in sections if s and s.strip())
