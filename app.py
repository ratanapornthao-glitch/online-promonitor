"""Online Promonitor dashboard.

Reads only the files the agents wrote to data/output/ (synthetic demo) or
data_real/output/ (real-data pilot), so it runs without an API key (safe for
public deployment on Streamlit Community Cloud).

Run: streamlit run app.py
"""
import copy
import html
import io
import math
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).parent
SOURCES = {
    "ข้อมูลจำลอง (สาธิตครบทุกแคมเปญ)": ROOT / "data" / "output",
    "ข้อมูลจริง (pilot 17 พ.ย. 2026)": ROOT / "data_real" / "output",
}
PLATFORMS = ["shopee", "lazada", "tiktok"]
# Margin simulator: GP / total platform fees (%) the team uses; edit here to change for everyone.
GP_DEFAULT = {"shopee": 19.26, "lazada": 18.73, "tiktok": 13.91}
OUR_PRODUCT_DEFAULT = "กันแดด"  # product shown first in the simulator
# Our products and GP rates are read from this Excel file (sheets "products" and "gp").
# The team edits it (or downloads it from the simulator page), then commits and pushes.
OUR_PRODUCTS_XLSX = ROOT / "data_real" / "our_products.xlsx"
# Fallback when the Excel file is missing or a product row is incomplete.
OUR_PRODUCTS = {
    "กันแดด": {"size": 30.0, "list_price": 650.0, "cost": 180.0,
               "discount": {"shopee": 20, "lazada": 15, "tiktok": 10}},
    "เซรั่ม": {"size": 30.0, "list_price": 590.0, "cost": 180.0,
              "discount": {"shopee": 30, "lazada": 30, "tiktok": 30}},
    "โฟมล้างหน้า": {"size": 100.0, "list_price": 290.0, "cost": 80.0,
                    "discount": {"shopee": 30, "lazada": 30, "tiktok": 30}},
    "มอยส์เจอไรเซอร์": {"size": 50.0, "list_price": 590.0, "cost": 180.0,
                         "discount": {"shopee": 30, "lazada": 30, "tiktok": 30}},
}
PLATFORM_LABEL = {"shopee": "Shopee", "lazada": "Lazada", "tiktok": "TikTok Shop"}


def platform_names(s: pd.Series) -> str:
    """Platforms a row was averaged over, in the usual order, e.g. 'Shopee, Lazada'."""
    return ", ".join(PLATFORM_LABEL[p] for p in PLATFORMS if p in set(s))


UNITS = ["ml", "g"]
for _v in OUR_PRODUCTS.values():  # break-even inputs per platform (THB), 0 until the team fills them
    _v["unit"] = "ml"
    _v["fixed_cost"] = {p: 0.0 for p in PLATFORMS}
    _v["target_profit"] = {p: 0.0 for p in PLATFORMS}
PRODUCT_COLS = ["product_type", "size_ml_g", "list_price", "cost"] + [f"discount_{p}" for p in PLATFORMS]
# Optional columns (older files may not have them): blank = 0, no warning.
MONEY_COLS = [f"{kind}_{p}" for kind in ("fixed_cost", "target_profit") for p in PLATFORMS]


def our_products_xlsx(ours: dict, gp: dict) -> bytes:
    """Our product inputs + GP rates as an Excel file (same layout the app reads back)."""
    en = {th: en for en, th in PRODUCT_TH.items()}
    products = pd.DataFrame([{"product_type": en[th], "size_ml_g": v["size"], "size_unit": v["unit"],
                              "list_price": v["list_price"],
                              "cost": v["cost"], **{f"discount_{p}": v["discount"][p] for p in PLATFORMS},
                              **{f"{kind}_{p}": v[kind][p] for kind in ("fixed_cost", "target_profit")
                                 for p in PLATFORMS}}
                             for th, v in ours.items()],
                            columns=PRODUCT_COLS[:2] + ["size_unit"] + PRODUCT_COLS[2:] + MONEY_COLS)
    rates = pd.DataFrame({"platform": PLATFORMS, "gp_pct": [gp[p] for p in PLATFORMS]})
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        products.to_excel(xw, sheet_name="products", index=False)
        rates.to_excel(xw, sheet_name="gp", index=False)
    return buf.getvalue()


@st.cache_data
def read_our_products(path: str, mtime: float) -> tuple[dict, dict, list]:
    """(products keyed by Thai label, GP % by platform, problems). Anything missing or not a
    number falls back to OUR_PRODUCTS / GP_DEFAULT, and is listed in problems."""
    ours, gp, problems = copy.deepcopy(OUR_PRODUCTS), dict(GP_DEFAULT), []
    if not mtime:
        return ours, gp, [f"ไม่พบไฟล์ {Path(path).name} ใช้ค่าตัวอย่างในโค้ด"]
    try:
        sheets = pd.read_excel(path, sheet_name=None)
    except Exception as e:  # unreadable file: keep the defaults, tell the user
        return ours, gp, [f"อ่าน {Path(path).name} ไม่ได้ ({e.__class__.__name__}) ใช้ค่าตัวอย่างในโค้ด"]
    for _, r in sheets.get("products", pd.DataFrame()).iterrows():
        th = PRODUCT_TH.get(str(r.get("product_type", "")).strip().lower())
        if th is None:
            problems.append(f"ไม่รู้จัก product_type “{r.get('product_type')}”")
            continue
        vals = {c: pd.to_numeric(r.get(c), errors="coerce") for c in PRODUCT_COLS[1:]}
        bad = [c for c, v in vals.items() if pd.isna(v)]
        if bad:
            problems.append(f"{th}: ช่อง {', '.join(bad)} ว่างหรือไม่ใช่ตัวเลข ใช้ค่าตัวอย่างแทนช่องนั้น")
        d = ours[th]
        unit = str(r.get("size_unit", "")).strip().lower()
        d["unit"] = unit if unit in UNITS else "ml"
        d["size"] = float(vals["size_ml_g"]) if pd.notna(vals["size_ml_g"]) else d["size"]
        d["list_price"] = float(vals["list_price"]) if pd.notna(vals["list_price"]) else d["list_price"]
        d["cost"] = float(vals["cost"]) if pd.notna(vals["cost"]) else d["cost"]
        for p in PLATFORMS:
            v = vals[f"discount_{p}"]
            d["discount"][p] = int(min(max(v, 0), 80)) if pd.notna(v) else d["discount"][p]
        for kind in ("fixed_cost", "target_profit"):
            for p in PLATFORMS:
                v = pd.to_numeric(r.get(f"{kind}_{p}"), errors="coerce")
                d[kind][p] = float(max(v, 0)) if pd.notna(v) else 0.0
    for _, r in sheets.get("gp", pd.DataFrame()).iterrows():
        p, v = str(r.get("platform", "")).strip().lower(), pd.to_numeric(r.get("gp_pct"), errors="coerce")
        if p in gp and pd.notna(v):
            gp[p] = float(v)
    return ours, gp, problems


def parse_baht(text: str) -> float | None:
    """'15,000' / '15000' / '฿15,000.50' -> 15000.5; None if it is not a number."""
    try:
        return max(0.0, float(str(text).replace(",", "").replace("฿", "").replace("บาท", "").strip() or 0))
    except ValueError:
        return None


def baht_input(container, label: str, value: float, key: str) -> float:
    """Money box that shows thousands separators (st.number_input cannot). Typed text is
    re-formatted as 15,000 after Enter; anything that is not a number keeps the last value."""
    last = f"{key}__last"
    if key not in st.session_state:
        st.session_state[key] = f"{value:,.0f}"
        st.session_state[last] = value

    def tidy():
        v = parse_baht(st.session_state[key])
        if v is not None:
            st.session_state[last] = v
        st.session_state[key] = f"{st.session_state[last]:,.0f}"

    container.text_input(label, key=key, on_change=tidy)
    return float(st.session_state[last])


def platform_table(rows: pd.DataFrame, gp: dict, our_list: float, our_sell: dict, order: list,
                   platforms: list, our_size: float | None = None, our_unit: str = "ml") -> pd.DataFrame:
    """One row per brand, metrics split by platform so each GP rate has its own column;
    only the given platforms are shown (and used for the list price).
    Cells are text: Streamlit draws numeric NaN as "None"; "–" = not sold there / price not visible."""
    cols = ["ราคาเต็ม", "ราคาขาย", "ค่า GP", "เหลือเข้าแบรนด์"]
    ours = pd.DataFrame([[our_list, our_sell[p], our_sell[p] * gp[p] / 100, our_sell[p] * (1 - gp[p] / 100)]
                         for p in platforms], columns=cols,
                        index=pd.MultiIndex.from_product([["แบรนด์เรา"], platforms], names=["brand", "platform"]))
    rows = rows[rows["platform"].isin(platforms)]
    by = pd.concat([ours, rows.groupby(["brand", "platform"])[cols].mean()])
    size = rows.groupby("brand")["size_ml_g"].median()

    def cell(b, p, metric):
        if (b, p) not in by.index:
            return "–"
        v = by.loc[(b, p), metric]
        if metric == "เหลือเข้าแบรนด์":
            return f"{v:,.0f} ({v / by.loc[(b, p), 'ราคาเต็ม'] * 100:.0f}%)"
        return f"{v:,.0f}"

    def list_range(b):
        v = by.loc[b, "ราคาเต็ม"]
        return f"{v.min():,.0f}" if v.min() == v.max() else f"{v.min():,.0f}–{v.max():,.0f}"

    out = pd.DataFrame(index=pd.Index(["แบรนด์เรา"] + order, name="แบรนด์"))
    size = pd.concat([size, pd.Series({"แบรนด์เรา": our_size})])
    out["ขนาด (ml/g)"] = [f"{size[b]:g}" if pd.notna(size.get(b)) else "–" for b in out.index]
    if our_size is not None:
        out.loc["แบรนด์เรา", "ขนาด (ml/g)"] = f"{our_size:g} {our_unit}"
    out["ราคาเต็ม"] = [list_range(b) for b in out.index]
    for p in platforms:  # grouped by platform: ราคาขาย | ค่า GP | เหลือเข้าแบรนด์
        for metric in cols[1:]:
            name = f"ค่า GP ({gp[p]:g}%)" if metric == "ค่า GP" else metric
            out[(PLATFORM_LABEL[p], name)] = [cell(b, p, metric) for b in out.index]
    return out


def platform_table_html(t: pd.DataFrame) -> str:
    """Two-row header: brand / size / list price span both rows, each platform spans its
    3 sub-columns. st.dataframe cannot draw grouped headers, so this is plain HTML."""
    esc = html.escape
    single = [c for c in t.columns if not isinstance(c, tuple)]
    groups = list(dict.fromkeys(c[0] for c in t.columns if isinstance(c, tuple)))
    sub = [c for c in t.columns if isinstance(c, tuple)]
    first = "".join(f"<th rowspan='2'>{esc(c)}</th>" for c in [t.index.name] + single)
    first += "".join(f"<th colspan='{sum(c[0] == g for c in sub)}' class='grp'>{esc(g)}</th>" for g in groups)
    second = "".join(f"<th{' class=grp' if i % 3 == 0 else ''}>{esc(c[1])}</th>" for i, c in enumerate(sub))
    body = ""
    for b, r in t.iterrows():
        cls = " class='ours'" if b == "แบรนด์เรา" else ""
        cells = "".join(f"<td>{esc(r[c])}</td>" for c in single)
        cells += "".join(f"<td{' class=grp' if i % 3 == 0 else ''}>{esc(r[c])}</td>" for i, c in enumerate(sub))
        body += f"<tr{cls}><td class='brand'>{esc(b)}</td>{cells}</tr>"
    style = """<style>
.pt-wrap{overflow-x:auto;margin-bottom:1rem}
.pt{border-collapse:collapse;width:100%;font-size:14px;white-space:nowrap}
.pt th,.pt td{border:1px solid rgba(128,128,128,.35);padding:6px 10px;text-align:center}
.pt thead th{background:rgba(128,128,128,.10);font-weight:600}
.pt .grp{border-left:2px solid rgba(128,128,128,.7)}
.pt td.brand{text-align:left}
.pt tr.ours td{font-weight:600;background:rgba(31,95,191,.08)}
</style>"""
    return f"{style}<div class='pt-wrap'><table class='pt'><thead><tr>{first}</tr><tr>{second}</tr></thead><tbody>{body}</tbody></table></div>"


PRODUCT_TH = {"sunscreen": "กันแดด", "serum": "เซรั่ม", "cleanser": "โฟมล้างหน้า", "moisturizer": "มอยส์เจอไรเซอร์"}
PRODUCT_KEY = {th: en for en, th in PRODUCT_TH.items()}

st.set_page_config(page_title="Online Promonitor", page_icon="🔎", layout="wide")

source = st.sidebar.radio("ชุดข้อมูล", list(SOURCES))
DATA = SOURCES[source]
METRICS = DATA / "metrics"
IS_REAL = DATA.parent.name == "data_real"


@st.cache_data
def load_csv(path: str, mtime: float) -> pd.DataFrame:
    """mtime is part of the cache key, so a re-run of analyze.py (new file, same path)
    is picked up after a redeploy instead of serving the cached old table."""
    p = Path(path)
    return pd.read_csv(p) if p.exists() else pd.DataFrame()


def load(name: str) -> pd.DataFrame:
    p = METRICS / f"{name}.csv"
    return load_csv(str(p), p.stat().st_mtime if p.exists() else 0.0)


NA_NOTE = "– = ไม่มีข้อมูล (screenshot ไม่มีราคาเต็มหรือราคาขาย จึงคำนวณส่วนลดไม่ได้)"


def heatmap(df: pd.DataFrame, cmap: str, fmt: str) -> None:
    """Coloured table; empty cells show a grey "–" (Streamlit draws numeric NaN as black "None").
    Cells are passed as text so the "–" survives, coloured by the numbers via gmap."""
    text = df.apply(lambda col: col.map(lambda v: "–" if pd.isna(v) else fmt.format(v)))
    st.dataframe(text.style.background_gradient(cmap=cmap, axis=None, gmap=df.to_numpy())
                     .apply(lambda _: df.isna().replace({True: "background-color: #f0f0f0; color: #555",
                                                         False: ""}), axis=None),
                 use_container_width=True)
    if df.isna().any().any():
        st.caption(NA_NOTE)


def normalize_brand(brand: pd.Series) -> pd.Series:
    """Same rule as src/analyze.py: spellings that differ only in case are one brand."""
    key = brand.str.strip().str.lower()
    canon = brand.groupby(key).agg(lambda s: s.value_counts().idxmax())
    return key.map(canon)


st.title("Online Promonitor")
st.caption("รู้โปรรู้เขา: ส่องโปรโมชันคู่แข่งข้าม Shopee, Lazada และ TikTok Shop เพื่อวางกลยุทธ์แคมเปญอัพเซลล์")

if not (DATA / "extracted.csv").exists():
    st.info("ยังไม่มีข้อมูล ใส่ screenshot ใน data/screenshots/<campaign>/ แล้วสั่ง Claude Code: \"รัน promonitor กับ <campaign>\"")
    st.stop()

extracted = pd.read_csv(DATA / "extracted.csv")
extracted["brand"] = normalize_brand(extracted["brand"])
N_CAMPAIGNS = extracted["campaign_name"].nunique()
NEED_MORE = ("ข้อมูลชุดนี้มีแคมเปญเดียว ตัวชี้วัดนี้ต้องเทียบอย่างน้อย 2 แคมเปญ (เช่น วันปกติกับช่วงแคมเปญ) "
             "จึงยังคำนวณไม่ได้")
# Order campaigns by date so the newest one is selected by default.
campaigns = (extracted.dropna(subset=["campaign_name"])
             .groupby("campaign_name")["snapshot_date"].min().sort_values().index.tolist())
campaign = st.sidebar.selectbox("แคมเปญ", campaigns, index=len(campaigns) - 1)
brands = sorted(extracted["brand"].dropna().unique())
picked = st.sidebar.multiselect("แบรนด์คู่แข่ง", brands, default=brands)
camp_type = extracted.loc[extracted.campaign_name == campaign, "campaign_type"].iloc[0]
st.sidebar.markdown(f"**ประเภทแคมเปญ:** {camp_type}")
st.sidebar.markdown(f"**Screenshot ทั้งหมด:** {len(extracted)}")

c1, c2, c3 = st.columns(3)
c1.metric("Screenshot ในแคมเปญนี้", int((extracted.campaign_name == campaign).sum()))
review_path = DATA / "review_queue.csv"
c2.metric("รอคนตรวจ", len(pd.read_csv(review_path)) if review_path.exists() else 0)
run_log_path = DATA / "run_log.csv"
if run_log_path.exists():
    log = pd.read_csv(run_log_path)
    row = log[log.campaign_name == campaign]
    if len(row):
        mins = int(row.minutes_to_insight.iloc[0])
        c3.metric("Time to Insight", f"{mins} นาที", f"ทำมือ ~{int(row.manual_baseline_minutes.iloc[0]) // 60} ชม.",
                  delta_color="off")
    else:
        c3.metric("แบรนด์", len(picked))
else:
    c3.metric("แบรนด์", len(picked))

if IS_REAL:
    st.warning("ข้อมูลจริงจากหน้าสินค้า 60 ภาพ แคปวันเดียว (17 พ.ย. 2026) ตัวเลขเป็นผลอ่านของ Agent ก่อนคนตรวจ "
               "(58 จาก 60 แถวติด flag) และ Shopee 9 ภาพมีแค่ราคาหลังโค้ด จึงไม่มีราคาก่อนโค้ด "
               "ใช้เพื่อทดสอบความแม่นยำของระบบ ไม่ใช่ข้อสรุปเกี่ยวกับแบรนด์")
elif (ROOT / "data" / "synthetic_truth.csv").exists():
    st.warning("ข้อมูลในหน้านี้เป็นข้อมูลสังเคราะห์ (synthetic) สำหรับสาธิตระบบ แบรนด์ทั้งหมดเป็นชื่อสมมติ")

CAMP = load("campaign_listing")
CAMP = CAMP[(CAMP.campaign_name == campaign) & CAMP.brand.isin(picked)] if not CAMP.empty else CAMP
HAS_CAMP = bool(not CAMP.empty and CAMP.has_campaign.any())  # synthetic data has no banner text

tab_brief, tab_campaign, tab_calendar, tab_channel, tab_upsell, tab_alert, tab_sim, tab_eval = st.tabs(
    ["สรุป Insight", "Campaign Pattern", "ปฏิทินโปรคู่แข่ง", "Channel Strategy", "กลไกอัพเซลล์",
     "สัญญาณเตือน", "Margin Simulator", "ความแม่นยำ Agent"])

with tab_brief:
    brief = DATA / "insights" / f"{campaign}.md"
    if brief.exists():
        st.markdown(brief.read_text(encoding="utf-8"))
    else:
        st.info("ยังไม่มี insight ของแคมเปญนี้ สั่ง analyst agent ใน Claude Code เพื่อสร้าง")

with tab_campaign:
    st.subheader("Campaign Uplift ตามประเภทแคมเปญ (pp เทียบวันปกติ)")
    by_type = load("uplift_by_type")
    if N_CAMPAIGNS < 2:
        st.info(NEED_MORE)
    elif by_type.empty:
        st.info("ต้องมีข้อมูลวันปกติ (normal) ของ SKU เดียวกันก่อน จึงจะคำนวณได้")
    else:
        by_type = by_type[by_type.brand.isin(picked)].set_index("brand")
        st.bar_chart(by_type)
        st.dataframe(by_type, use_container_width=True)
    if HAS_CAMP:
        st.subheader("ส่วนลดตอนมีแคมเปญ เทียบกับไม่มีแคมเปญ (ในวันเดียวกัน)")
        c = CAMP.dropna(subset=["discount_depth_pct"])
        g = c.groupby(["brand", "has_campaign"]).discount_depth_pct.agg(["mean", "size"]).unstack("has_campaign")
        cmp_ = pd.DataFrame(index=g.index)
        cmp_["มีแคมเปญ (%)"] = g.get(("mean", True))
        cmp_["ไม่มีแคมเปญ (%)"] = g.get(("mean", False))
        cmp_["ต่างกัน (pp)"] = cmp_["มีแคมเปญ (%)"] - cmp_["ไม่มีแคมเปญ (%)"]
        cmp_["จำนวน listing (มี / ไม่มี)"] = [f"{int(a) if pd.notna(a) else 0} / {int(b) if pd.notna(b) else 0}"
                                            for a, b in zip(g.get(("size", True)), g.get(("size", False)))]
        allrow = c.groupby("has_campaign").discount_depth_pct.agg(["mean", "size"])
        cmp_.loc["ทุกแบรนด์"] = [allrow["mean"].get(True), allrow["mean"].get(False),
                                 allrow["mean"].get(True, float("nan")) - allrow["mean"].get(False, float("nan")),
                                 f"{int(allrow['size'].get(True, 0))} / {int(allrow['size'].get(False, 0))}"]
        fmt4 = {"มีแคมเปญ (%)": "{:.1f}", "ไม่มีแคมเปญ (%)": "{:.1f}", "ต่างกัน (pp)": "{:+.1f}",
                "จำนวน listing (มี / ไม่มี)": "{}"}
        st.dataframe(cmp_.apply(lambda col: col.map(lambda v: "–" if pd.isna(v) else fmt4[col.name].format(v))),
                     use_container_width=True)
        st.caption("ใช้แทน Campaign Uplift ชั่วคราวเมื่อมีข้อมูลวันเดียว เทียบส่วนลดเฉลี่ยของ listing ที่มีแบนเนอร์แคมเปญที่ยังไม่หมดเขต "
                   "กับ listing ที่ไม่มี ตัวอย่างน้อยและเป็นคนละสินค้า/แพลตฟอร์ม ตัวเลขจึง **อาจ** สะท้อนการเลือกสินค้าเข้าแคมเปญ "
                   "มากกว่าผลของแคมเปญเอง")
    breadth = load("promo_breadth")
    if not breadth.empty:
        st.subheader("Promo Breadth: % ของรายการที่ร่วมโปร")
        b = breadth[(breadth.campaign_name == campaign) & breadth.brand.isin(picked)]
        st.bar_chart(b.set_index("brand")["promo_breadth_pct"])

with tab_calendar:
    tl = load("campaign_timeline")
    tl = tl[(tl.campaign_name == campaign) & tl.brand.isin(picked)] if not tl.empty else tl
    if not tl.empty:
        st.subheader("ไทม์ไลน์แคมเปญคู่แข่ง (จากแบนเนอร์ในภาพ)")
        snap = pd.Timestamp(tl.snapshot_date.iloc[0])
        tl = tl.assign(row=tl.brand + " · " + tl.platform.map(PLATFORM_LABEL),
                       start=pd.to_datetime(tl.start_date), end=pd.to_datetime(tl.end_date) + pd.Timedelta(days=1),
                       ผู้จัด=tl.organizer.map({"platform": "แพลตฟอร์มจัด", "brand": "แบรนด์จัดเอง (สันนิษฐาน)"}))
        dated = tl[tl.start.notna() & (tl.end >= snap - pd.Timedelta(days=30))].copy()
        dated["ป้าย"] = dated.campaign_label + dated.status.map({"ended": " (จบแล้ว)"}).fillna("")
        dated["ช่วง"] = dated.start.dt.strftime("%d/%m") + "–" + (dated.end - pd.Timedelta(days=1)).dt.strftime("%d/%m")
        if not dated.empty:
            dated["แถว"] = dated.row + " — " + dated["ป้าย"]  # one row per campaign: no overlapping labels
            order = dated.sort_values(["row", "start"])["แถว"].tolist()
            bars = alt.Chart(dated).mark_bar(cornerRadius=3).encode(
                y=alt.Y("แถว:N", title=None, sort=order, axis=alt.Axis(labelLimit=420)),
                x=alt.X("start:T", title=None, axis=alt.Axis(format="%d %b", tickCount="day")),
                x2="end:T",
                color=alt.Color("ผู้จัด:N", scale=alt.Scale(domain=["แพลตฟอร์มจัด", "แบรนด์จัดเอง (สันนิษฐาน)"],
                                                            range=["#9e9e9e", "#1f5fbf"]),
                                legend=alt.Legend(orient="bottom", title=None)),
                opacity=alt.condition(alt.datum.status == "ended", alt.value(0.35), alt.value(1.0)),
                tooltip=[alt.Tooltip("row:N", title="แบรนด์ · แพลตฟอร์ม"), alt.Tooltip("ป้าย:N", title="แคมเปญ"),
                         alt.Tooltip("ช่วง:N", title="วันที่"), "ผู้จัด:N",
                         alt.Tooltip("listings:Q", title="จำนวนภาพที่เห็น")])
            today = alt.Chart(pd.DataFrame({"d": [snap]})).mark_rule(color="#e63946", strokeDash=[4, 3],
                                                                   size=2).encode(x="d:T")
            st.altair_chart((bars + today).properties(height=26 * len(order) + 50), use_container_width=True)
            st.caption(f"แถบ = ช่วงวันที่ที่เขียนบนแบนเนอร์ เส้นแดงประ = วันที่แคปหน้าจอ ({snap:%d/%m/%Y}) "
                       "แถบจาง = แคมเปญจบแล้วแต่แบนเนอร์ยังแสดงอยู่ ผู้จัดเป็นการสันนิษฐานจากชื่อแบนเนอร์")
        undated = tl[tl.start.isna()]
        if not undated.empty:
            u = (undated.groupby("row").campaign_label.agg(lambda x: ", ".join(sorted(set(x)))))
            st.markdown("**แคมเปญที่เห็นแต่ไม่มีวันที่บนหน้า:** " + " · ".join(f"{r}: {c}" for r, c in u.items()))
        if (tl.status == "ended").any():
            st.caption("แบนเนอร์ที่หมดเขตแล้วแต่ยังแสดงอยู่ ดูรายละเอียดที่แท็บสัญญาณเตือน")
        quiet = sorted(set(picked) - set(tl.brand))
        if quiet:
            st.caption(f"ไม่พบแบนเนอร์แคมเปญในภาพของ: {', '.join(quiet)}")
        st.divider()
    st.subheader("Competitor Promo Calendar: ส่วนลดเฉลี่ยของแต่ละแคมเปญ (%)")
    cal = load("promo_calendar")
    if N_CAMPAIGNS < 2:
        st.info("ปฏิทินโปรต้องมีหลายแคมเปญเรียงตามเวลา ตอนนี้มีแคมเปญเดียว ตารางด้านล่างจึงเป็นแค่จุดเริ่มต้น")
    if cal.empty:
        st.info("ยังไม่มีข้อมูลปฏิทิน รัน python src/analyze.py")
    else:
        cal = cal[cal.brand.isin(picked)]
        plat = st.radio("แพลตฟอร์ม", ["ทั้งหมด"] + PLATFORMS, horizontal=True, key="cal_platform")
        if plat != "ทั้งหมด":
            cal = cal[cal.platform == plat]
        cal = cal.assign(campaign=cal.start_date + " · " + cal.campaign_name)
        heat = cal.pivot_table(index="brand", columns="campaign", values="avg_discount_pct", aggfunc="mean")
        heatmap(heat, "Reds", "{:.1f}")
        st.caption("แถว = คู่แข่ง, คอลัมน์ = แคมเปญเรียงตามวันที่ ใช้ดูจังหวะว่าใครอัดโปรหนักช่วงไหน")
        st.subheader("รายละเอียดต่อแคมเปญ")
        st.dataframe(cal.drop(columns="campaign"), use_container_width=True, hide_index=True)
    freq = load("promo_frequency")
    if not freq.empty:
        st.subheader("Promo Frequency: จำนวนแคมเปญที่เข้าร่วมต่อเดือน")
        f = freq[freq.brand.isin(picked)]
        st.dataframe(f.pivot_table(index=["brand", "platform"], columns="month",
                                   values="campaigns_joined", fill_value=0),
                     use_container_width=True)

with tab_channel:
    st.subheader("ส่วนลดเฉลี่ย: แบรนด์ × แพลตฟอร์ม")
    depth = load("channel_depth")
    if not depth.empty:
        d = depth[(depth.campaign_type == camp_type) & depth.brand.isin(picked)]
        heat = d.pivot(index="brand", columns="platform", values="avg_discount_pct").reindex(columns=PLATFORMS)
        heatmap(heat, "Blues", "{:.1f}%")
        if (DATA.parent / "manual_prices.csv").exists():
            st.caption("บางรายการ (เช่น innisfree, CeraVe, INGU บน Shopee) คนเติมราคาเต็ม/ราคาขายเอง "
                       "เพราะหน้าสินค้าไม่แสดงราคาขีดฆ่าหรือแสดงแค่ราคาหลังโค้ด (ที่มา: data_real/manual_prices.csv)")
    if HAS_CAMP:
        st.subheader("ใครทำแคมเปญบนแพลตฟอร์มไหน (จากแบนเนอร์ในภาพ)")
        cov = (CAMP.groupby(["brand", "platform"]).has_campaign.mean() * 100).unstack().reindex(columns=PLATFORMS)
        heatmap(cov, "Greens", "{:.0f}%")
        n_live, n_all = int(CAMP.has_campaign.sum()), len(CAMP)
        st.caption(f"% ของ listing ที่มีแบนเนอร์แคมเปญที่ยังไม่หมดเขต รวม {n_live} จาก {n_all} listing "
                   f"({n_all - n_live} listing ไม่พบแคมเปญ)")

        def labels_by_platform(df, col):
            parts = []
            for p in PLATFORMS:
                names = sorted({n for v in df.loc[df.platform == p, col] if isinstance(v, str) and v
                                for n in v.split(";")})
                if names:
                    parts.append(f"{PLATFORM_LABEL[p]}: {', '.join(names)}")
            return " · ".join(parts) or "–"

        who = pd.DataFrame({
            "แบรนด์จัดเอง (สันนิษฐาน)": CAMP.groupby("brand").apply(labels_by_platform, "brand_campaigns"),
            "เข้าร่วมแคมเปญของแพลตฟอร์ม": CAMP.groupby("brand").apply(labels_by_platform, "platform_campaigns"),
            "ไม่พบแคมเปญบน": CAMP.groupby("brand").apply(
                lambda d: ", ".join(PLATFORM_LABEL[p] for p in PLATFORMS
                                    if p in set(d.platform) and not d[d.platform == p].has_campaign.any()) or "–"),
        })
        st.subheader("แคมเปญของแพลตฟอร์ม vs แคมเปญที่แบรนด์จัดเอง")
        st.dataframe(who, use_container_width=True)
        st.caption("แคมเปญของแพลตฟอร์ม = Mid-Month Brands Sale, Shopee ทุกวันที่ 15, Flash Sale, LazFlash "
                   "ที่เหลือเป็นแบนเนอร์ของร้าน จึงสันนิษฐานว่าแบรนด์จัดและออกเงินเอง (แบรนด์อาจได้ส่วนร่วมจากแพลตฟอร์ม)")
    share = load("best_channel_share")
    if not share.empty:
        st.subheader("Best Channel Share: แพลตฟอร์มที่ถูกที่สุด (% ของ SKU)")
        s = share[(share.campaign_name == campaign) & share.brand.isin(picked)]
        st.dataframe(s.pivot(index="brand", columns="platform", values="best_channel_share_pct")
                      .reindex(columns=PLATFORMS).fillna(0), use_container_width=True)

with tab_upsell:
    mix = load("upsell_mix")
    if not mix.empty:
        st.subheader("Upsell Mechanic Mix")
        m = mix[(mix.campaign_type == camp_type) & mix.brand.isin(picked)]
        pivot = m.pivot_table(index=["brand", "platform"], columns="upsell_mechanic",
                              values="share_pct", fill_value=0)
        pivot.index = [f"{b} · {p}" for b, p in pivot.index]  # bar_chart needs a flat index
        st.bar_chart(pivot)
    thr = load("upsell_threshold")
    if not thr.empty:
        st.subheader("เกณฑ์ขั้นต่ำของโปรอัพเซลล์")
        st.dataframe(thr[(thr.campaign_type == camp_type) & thr.brand.isin(picked)],
                     use_container_width=True, hide_index=True)

with tab_alert:
    tla = load("campaign_timeline")
    tla = tla[(tla.campaign_name == campaign) & tla.brand.isin(picked)] if not tla.empty else tla
    if not tla.empty:
        running = tla[tla.status == "running"]
        if camp_type == "normal" and not running.empty:
            st.subheader("“วันปกติ” นี้มีแคมเปญทับอยู่")
            st.warning(f"แคมเปญนี้ตั้งเป็นวันปกติ แต่วันที่แคปมีแคมเปญกำลังวิ่งอยู่ {running.campaign_label.nunique()} แคมเปญ "
                       f"ใน {running.brand.nunique()} แบรนด์ ({', '.join(sorted(running.brand.unique()))}) "
                       "ส่วนลดที่เห็นจึงอาจสูงกว่าราคาปกติจริง ไม่ควรใช้เป็น baseline ของ Campaign Uplift")
            st.dataframe(running.assign(แพลตฟอร์ม=running.platform.map(PLATFORM_LABEL))
                         [["brand", "แพลตฟอร์ม", "campaign_label", "start_date", "end_date"]]
                         .rename(columns={"brand": "แบรนด์", "campaign_label": "แคมเปญ",
                                          "start_date": "เริ่ม", "end_date": "จบ"}),
                         use_container_width=True, hide_index=True)
        ended = tla[tla.status == "ended"]
        if not ended.empty:
            st.subheader("แบนเนอร์หมดเขตแล้วแต่ยังแสดงบนหน้าสินค้า")
            st.warning("ราคาเต็มหรือส่วนลดที่เห็นบนหน้าเหล่านี้อาจอิงโปรที่จบไปแล้ว ควรตรวจก่อนใช้ตัวเลข")
            st.dataframe(ended.assign(แพลตฟอร์ม=ended.platform.map(PLATFORM_LABEL))
                         [["brand", "แพลตฟอร์ม", "campaign_label", "start_date", "end_date", "listings"]]
                         .rename(columns={"brand": "แบรนด์", "campaign_label": "แคมเปญ", "start_date": "เริ่ม",
                                          "end_date": "จบ", "listings": "จำนวนภาพ"}),
                         use_container_width=True, hide_index=True)
    fake = load("fake_discount")
    st.subheader("ราคาเต็มถูกปรับขึ้นก่อนลด (อาจเป็น fake discount)")
    f = fake[(fake.campaign_name == campaign) & fake.brand.isin(picked)] if not fake.empty else fake
    if N_CAMPAIGNS < 2:
        st.info(NEED_MORE)
    elif f.empty:
        st.success("ไม่พบในแคมเปญนี้")
    else:
        st.dataframe(f, use_container_width=True, hide_index=True)
    if review_path.exists():
        st.subheader("รายการที่ Agent ไม่มั่นใจ (รอคนตรวจ)")
        st.dataframe(pd.read_csv(review_path), use_container_width=True, hide_index=True)

with tab_sim:
    st.subheader("Price Match Margin Simulator")
    st.caption("กรอกตัวเลขของแบรนด์เราเอง (GP คู่แข่งไม่เปิดเผย ใช้เฉพาะของเรา) ค่า GP เริ่มต้นเป็นอัตราที่ทีมตั้งไว้ "
               "ข้อมูลสินค้าแก้บนหน้านี้ได้และจำแยกตามประเภทสินค้าจนกว่าจะรีเฟรช "
               f"ค่าเริ่มต้นอ่านจาก {OUR_PRODUCTS_XLSX.parent.name}/{OUR_PRODUCTS_XLSX.name}")
    # Each product type keeps its own inputs. Streamlit drops a widget's value once the widget
    # is not drawn, so the values live in session_state["ours"] and are fed back as defaults.
    file_products, file_gp, file_problems = read_our_products(
        str(OUR_PRODUCTS_XLSX), OUR_PRODUCTS_XLSX.stat().st_mtime if OUR_PRODUCTS_XLSX.exists() else 0.0)
    for msg in file_problems:
        st.warning(msg)
    if "ours" not in st.session_state:
        st.session_state["ours"] = copy.deepcopy(file_products)
    ours = st.session_state["ours"]
    product_names = list(OUR_PRODUCTS)
    a, b = st.columns(2)
    our_product = a.selectbox("ประเภทสินค้าของเรา (เลือกเพื่อกรอก/แก้ข้อมูล)", product_names,
                              index=product_names.index(OUR_PRODUCT_DEFAULT), key="our_product")
    cur = ours[our_product]
    k = PRODUCT_KEY[our_product]
    b1, b2 = b.columns([3, 1])
    cur["size"] = float(b1.number_input("ขนาดสินค้าของเรา", min_value=1, value=int(round(cur["size"])), step=5,
                                        key=f"size_{k}"))
    cur["unit"] = b2.selectbox("หน่วย", UNITS, index=UNITS.index(cur["unit"]), key=f"unit_{k}")
    cur["list_price"] = a.number_input("ราคาเต็มของเรา (บาท)", min_value=1.0, value=cur["list_price"],
                                       step=10.0, key=f"list_{k}")
    cur["cost"] = b.number_input("ต้นทุนสินค้าต่อชิ้น (บาท)", min_value=0.0, value=cur["cost"], step=10.0,
                                 key=f"cost_{k}")
    gross = cur["list_price"] - cur["cost"]
    m1, m2 = st.columns(2)
    m1.metric("กำไรขั้นต้นต่อชิ้น (ราคาเต็ม − ต้นทุน)", f"{gross:,.0f} บาท",
              help="ยังไม่หักส่วนลดและค่า GP ใช้ดูว่าราคาที่ตั้งเหลือกำไรจากต้นทุนเท่าไหร่")
    m2.metric("กำไรขั้นต้น % ของราคาเต็ม", f"{gross / cur['list_price'] * 100:.1f}%")
    st.markdown(f"**ส่วนลดที่จะให้ในแต่ละแพลตฟอร์ม (%) · {our_product}**")
    d = st.columns(3)
    for i, p in enumerate(PLATFORMS):
        cur["discount"][p] = d[i].slider(PLATFORM_LABEL[p], 0, 80, cur["discount"][p], key=f"disc_{p}_{k}")
    our_size, list_price, cost, discount = cur["size"], cur["list_price"], cur["cost"], cur["discount"]
    our_sell = {p: list_price * (1 - discount[p] / 100) for p in PLATFORMS}
    st.markdown("**GP / ค่าธรรมเนียมรวมของแต่ละแพลตฟอร์ม (%)**")
    g = st.columns(3)
    gp = {p: g[i].number_input(p, min_value=0.0, max_value=60.0, value=file_gp[p],
                               step=0.5, key=f"gp_{p}") for i, p in enumerate(PLATFORMS)}
    sim = pd.DataFrame({
        "platform": PLATFORMS,
        "ส่วนลด %": [discount[p] for p in PLATFORMS],
        "ราคาขาย": [our_sell[p] for p in PLATFORMS],
        "กำไรก่อนหัก GP": [our_sell[p] - cost for p in PLATFORMS],
        "ค่า GP": [our_sell[p] * gp[p] / 100 for p in PLATFORMS],
    })
    PROFIT_COL = "กำไรต่อชิ้น (หลังส่วนลดและ GP)"
    sim["เงินที่แบรนด์ได้รับต่อชิ้น"] = sim["ราคาขาย"] - sim["ค่า GP"]
    sim[PROFIT_COL] = sim["เงินที่แบรนด์ได้รับต่อชิ้น"] - cost
    sim["margin_%"] = sim[PROFIT_COL] / sim["ราคาขาย"] * 100
    st.dataframe(sim.set_index("platform").style.format("{:,.1f}").format("{:d}%", subset=["ส่วนลด %"]), use_container_width=True)
    best = sim.loc[sim[PROFIT_COL].idxmax(), "platform"]
    st.info(f"ด้วยส่วนลดที่ตั้งไว้ ({', '.join(f'{PLATFORM_LABEL[p]} {discount[p]}%' for p in PLATFORMS)}) "
            f"{PLATFORM_LABEL[best]} เหลือกำไรต่อชิ้น (หลังส่วนลดและ GP) มากที่สุด")
    if (sim[PROFIT_COL] < 0).any():
        st.error("ระดับส่วนลดนี้ขาดทุนในบางแพลตฟอร์ม")

    st.markdown(f"**จุดคุ้มทุนและเป้ากำไร (ต่อแพลตฟอร์ม) · {our_product}**")
    st.caption("ค่าใช้จ่ายคงที่ = เงินที่จ่ายก้อนเดียวไม่ว่าจะขายได้กี่ชิ้น เช่น งบโฆษณา/แคมเปญ "
               "ต้องขายให้กำไรต่อชิ้น (หลังส่วนลดและ GP) รวมกันจนเท่ากับก้อนนี้จึงคืนทุน")
    fc = st.columns(3)
    for i, p in enumerate(PLATFORMS):
        cur["fixed_cost"][p] = baht_input(fc[i], f"ค่าใช้จ่ายคงที่ {PLATFORM_LABEL[p]} (บาท)",
                                          float(cur["fixed_cost"][p]), key=f"fixed_{p}_{k}")
        cur["target_profit"][p] = baht_input(fc[i], f"เป้ากำไร {PLATFORM_LABEL[p]} (บาท)",
                                             float(cur["target_profit"][p]), key=f"target_{p}_{k}")

    def units_needed(amount: float, per_unit: float) -> str:
        return "ขาดทุนทุกชิ้น" if per_unit <= 0 else f"{math.ceil(amount / per_unit):,} ชิ้น"

    unit_profit = dict(zip(PLATFORMS, sim[PROFIT_COL]))
    min_price = {p: cost / (1 - gp[p] / 100) for p in PLATFORMS}  # price where (price − GP) = cost
    be = pd.DataFrame(index=pd.Index([PLATFORM_LABEL[p] for p in PLATFORMS], name="แพลตฟอร์ม"))
    be[PROFIT_COL] = [f"{unit_profit[p]:,.1f}" for p in PLATFORMS]
    be["ราคาขายต่ำสุดที่ไม่ขาดทุน"] = [f"{min_price[p]:,.1f}" for p in PLATFORMS]
    be["ลดได้สูงสุด"] = [f"{max(0.0, (1 - min_price[p] / list_price) * 100):.1f}%" for p in PLATFORMS]
    be["ขายกี่ชิ้นถึงคืนทุน"] = [units_needed(cur["fixed_cost"][p], unit_profit[p]) for p in PLATFORMS]
    be["ขายกี่ชิ้นถึงได้กำไรตามเป้า"] = [units_needed(cur["fixed_cost"][p] + cur["target_profit"][p], unit_profit[p])
                                       for p in PLATFORMS]
    st.dataframe(be, use_container_width=True)
    st.caption("ราคาขายต่ำสุดที่ไม่ขาดทุน = ต้นทุน ÷ (1 − GP%) · ลดได้สูงสุด = 1 − ราคาต่ำสุด ÷ ราคาเต็ม · "
               "จำนวนชิ้น = (ค่าใช้จ่ายคงที่ + เป้ากำไร) ÷ กำไรต่อชิ้น (หลังส่วนลดและ GP) ปัดขึ้น")
    saved = pd.DataFrame({n: {"ขนาด": f"{v['size']:g} {v['unit']}", "ราคาเต็ม": f"{v['list_price']:,.0f}",
                              "ต้นทุน": f"{v['cost']:,.0f}",
                              **{f"ส่วนลด {PLATFORM_LABEL[p]}": f"{v['discount'][p]}%" for p in PLATFORMS},
                              **{f"ค่าใช้จ่ายคงที่ {PLATFORM_LABEL[p]}": f"{v['fixed_cost'][p]:,.0f}" for p in PLATFORMS},
                              **{f"เป้ากำไร {PLATFORM_LABEL[p]}": f"{v['target_profit'][p]:,.0f}" for p in PLATFORMS}}
                          for n, v in ours.items()}).T
    saved.index.name = "สินค้าของเรา"
    st.markdown("**ข้อมูลสินค้าของเราที่กรอกไว้ (ทุกประเภท)**")
    st.dataframe(saved, use_container_width=True)
    st.download_button("ดาวน์โหลดข้อมูลสินค้าและ GP เป็น Excel", our_products_xlsx(ours, gp),
                       file_name=OUR_PRODUCTS_XLSX.name,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.caption("ค่าที่กรอกจะจำแยกตามประเภทสินค้าจนกว่าจะรีเฟรชหน้า ถ้าจะเก็บถาวรให้ทุกคนเห็น: กดดาวน์โหลด "
               f"แล้วนำไฟล์ไปแทน {OUR_PRODUCTS_XLSX.parent.name}/{OUR_PRODUCTS_XLSX.name} ในโฟลเดอร์โปรเจกต์ "
               "จากนั้น commit + push (หรือแก้ไฟล์ Excel นั้นโดยตรงก็ได้)")

    st.subheader("เทียบคู่แข่งรายสินค้า: จากราคาเต็ม เหลือเข้าแบรนด์จริงกี่บาท")
    st.caption("จับคู่สินค้าประเภทเดียวกันของแต่ละแบรนด์ แท่งยาวเท่าราคาเต็ม (บาท) แบ่งเป็น ส่วนที่ลดตามโปร, "
               "ค่า GP ที่แพลตฟอร์มหัก และเงินที่เหลือเข้าแบรนด์ (ก่อนหักต้นทุนสินค้า) ราคามาจากหน้าสินค้าจริง"
               "ในแคมเปญที่เลือก ส่วน GP ใช้ค่าที่กรอกด้านบน สันนิษฐานว่าทุกแบรนด์จ่าย GP อัตราเดียวกัน "
               "(GP จริงของคู่แข่งไม่เปิดเผย) ใช้เทียบกันเองเท่านั้น ไม่ใช่กำไรจริงของคู่แข่ง "
               "แถว “แบรนด์เรา” ใช้ราคาเต็ม ส่วนลดรายแพลตฟอร์ม และ GP ที่ตั้งใน simulator ด้านบน")
    comp = extracted[(extracted.campaign_name == campaign) & extracted.brand.isin(picked)].copy()
    for col in ["list_price", "display_price", "shop_voucher_thb", "size_ml_g"]:
        comp[col] = pd.to_numeric(comp[col], errors="coerce")
    comp["effective_price"] = comp["display_price"] - comp["shop_voucher_thb"].fillna(0)
    manual_path = DATA.parent / "manual_prices.csv"  # human-entered fills, kept out of extracted.csv
    manual = pd.read_csv(manual_path).set_index("screenshot_file") if manual_path.exists() else None
    fill = pd.Series(False, index=comp.index)
    if manual is not None:
        fill = comp["screenshot_file"].isin(manual.index)
        for col in ["size_ml_g", "list_price", "effective_price"]:
            if col in manual.columns:
                comp.loc[fill, col] = comp.loc[fill, col].fillna(comp.loc[fill, "screenshot_file"].map(manual[col]))
    # Product type comes from the file name: <brand>_<sku-hint>_<platform>_<date>.png
    comp["product"] = comp["screenshot_file"].str.split("_").str[1].map(PRODUCT_TH).fillna(
        comp["screenshot_file"].str.split("_").str[1])
    comp["ราคาเต็ม"] = comp["list_price"]
    comp["ลดตามโปร"] = comp["list_price"] - comp["effective_price"]
    comp["ราคาขาย"] = comp["effective_price"]
    comp["ค่า GP"] = comp["effective_price"] * comp["platform"].map(gp) / 100
    comp["เหลือเข้าแบรนด์"] = comp["effective_price"] - comp["ค่า GP"]
    money = ["ราคาเต็ม", "ลดตามโปร", "ราคาขาย", "ค่า GP", "เหลือเข้าแบรนด์"]
    valid = comp.dropna(subset=money)

    f1, f2 = st.columns(2)
    prod = f1.selectbox("ประเภทสินค้าของเรา (ที่จะเทียบ)", product_names,
                        index=product_names.index(our_product), key="cmp_product")
    # "แบรนด์เรา" rows below use the saved inputs of the product picked here
    sel = ours[prod]
    our_size, our_unit, list_price = sel["size"], sel["unit"], sel["list_price"]
    our_sell = {p: list_price * (1 - sel["discount"][p] / 100) for p in PLATFORMS}
    f1.caption(f"แบรนด์เรา: {prod} {our_size:g} {our_unit} ราคาเต็ม {list_price:,.0f} บาท ส่วนลด "
               + ", ".join(f"{PLATFORM_LABEL[p]} {sel['discount'][p]}%" for p in PLATFORMS))
    view = f2.radio("แพลตฟอร์ม", ["เฉลี่ยทุกแพลตฟอร์ม"] + PLATFORMS, horizontal=True, key="keep_platform")
    shown = valid[valid["product"] == prod]
    if view != "เฉลี่ยทุกแพลตฟอร์ม":
        shown = shown[shown.platform == view]
    if shown.empty:
        st.info("ไม่มีรายการที่มีทั้งราคาเต็มและราคาขายในแคมเปญ/แบรนด์/สินค้า/แพลตฟอร์มที่เลือก")
    else:
        table = (shown.groupby("brand")
                      .agg(**{"ขนาด (ml/g)": ("size_ml_g", "median"), "แพลตฟอร์ม": ("platform", platform_names)},
                           **{m: (m, "mean") for m in money}))
        ps = PLATFORMS if view == "เฉลี่ยทุกแพลตฟอร์ม" else [view]
        sell = sum(our_sell[p] for p in ps) / len(ps)
        fee = sum(our_sell[p] * gp[p] / 100 for p in ps) / len(ps)
        our_where = "ทุกแพลตฟอร์ม (เฉลี่ย)" if view == "เฉลี่ยทุกแพลตฟอร์ม" else PLATFORM_LABEL[view]
        table.loc["แบรนด์เรา"] = [our_size, our_where, list_price, list_price - sell, sell, fee, sell - fee]
        table["เหลือ % ของราคาเต็ม"] = table["เหลือเข้าแบรนด์"] / table["ราคาเต็ม"] * 100
        table = table.sort_values("เหลือ % ของราคาเต็ม")
        labels = {b: (f"{b} ({r['ขนาด (ml/g)']:g} {our_unit if b == 'แบรนด์เรา' else 'ml/g'})"
                      if pd.notna(r["ขนาด (ml/g)"]) else b)
                  for b, r in table.iterrows()}
        parts = ["ลดตามโปร", "ค่า GP", "เหลือเข้าแบรนด์"]
        long = (table[parts].rename(index=labels).reset_index(names="brand")
                .melt("brand", var_name="ส่วน", value_name="บาท"))
        long["ลำดับ"] = long["ส่วน"].map({p: i for i, p in enumerate(parts)})
        chart = (alt.Chart(long).mark_bar()
                 .encode(y=alt.Y("brand:N", sort=[labels[b] for b in table.index], title=None,
                                 axis=alt.Axis(labelLimit=240)),
                         x=alt.X("บาท:Q", stack="zero", title="บาท (ความยาวแท่งรวม = ราคาเต็ม)"),
                         color=alt.Color("ส่วน:N", sort=parts,
                                         scale=alt.Scale(domain=parts, range=["#f4a261", "#bdbdbd", "#1f5fbf"]),
                                         legend=alt.Legend(orient="bottom", title=None)),
                         order=alt.Order("ลำดับ:Q"),
                         tooltip=["brand", "ส่วน", alt.Tooltip("บาท:Q", format=",.0f")])
                 .properties(height=46 * len(table) + 40))
        st.altair_chart(chart, use_container_width=True)
        st.markdown(f"**ตัวเลข{'แยกตามแพลตฟอร์ม' if view == 'เฉลี่ยทุกแพลตฟอร์ม' else 'บน ' + PLATFORM_LABEL[view]} ({prod})** · เหลือเข้าแบรนด์ แสดงเป็น บาท (% ของราคาเต็ม) "
                    "· – = ไม่มีขายบนแพลตฟอร์มนั้น หรือ screenshot ไม่เห็นราคา")
        st.html(platform_table_html(platform_table(valid[valid["product"] == prod], gp, list_price, our_sell,
                                                   [b for b in table.index if b != "แบรนด์เรา"],
                                                   PLATFORMS if view == "เฉลี่ยทุกแพลตฟอร์ม" else [view], our_size,
                                                   our_unit)))
        rivals = table.drop(index="แบรนด์เรา")
        low = rivals["เหลือ % ของราคาเต็ม"].idxmin()
        r = rivals.loc[low]
        where = "เฉลี่ยทุกแพลตฟอร์ม" if view == "เฉลี่ยทุกแพลตฟอร์ม" else f"บน {view}"
        st.info(f"{prod} ของ {low} ({where}): ราคาเต็ม {r['ราคาเต็ม']:,.0f} บาท ลดตามโปร {r['ลดตามโปร']:,.0f} บาท "
                f"ขายจริง {r['ราคาขาย']:,.0f} บาท โดนค่า GP {r['ค่า GP']:,.0f} บาท เหลือเข้าแบรนด์ "
                f"{r['เหลือเข้าแบรนด์']:,.0f} บาท ({r['เหลือ % ของราคาเต็ม']:.0f}% ของราคาเต็ม) น้อยที่สุดในกลุ่ม "
                f"แปลว่าอาจยอมเสีย margin มากที่สุดเพื่อดันยอด")
        used = comp[fill & comp.index.isin(shown.index)]
        if len(used):
            st.caption(f"มี {len(used)} รายการที่คนเติมราคาเอง ({', '.join(sorted(used.brand.unique()))} บน "
                       f"{', '.join(sorted(used.platform.unique()))}): ราคาเต็ม/ราคาขาย/ขนาดที่หน้าสินค้าไม่แสดง "
                       f"เติมจาก ground_truth.xlsx ที่คนตรวจไว้ ที่มารายแถวอยู่ใน {manual_path.parent.name}/manual_prices.csv")
        missing = int((comp["product"] == prod).sum() - (valid["product"] == prod).sum())
        if missing:
            st.caption(f"ไม่นับ {missing} รายการ{prod}ที่ไม่เห็นราคาเต็มหรือราคาขายใน screenshot")

with tab_eval:
    for live in sorted(METRICS.glob("evaluation_*.csv")):
        if live.name.startswith("evaluation_errors_"):
            continue
        camp = live.stem.removeprefix("evaluation_")
        if IS_REAL:
            st.subheader(f"Agent อ่านหน้าสินค้าจริง 60 ภาพ ({camp}, ก่อนคนตรวจ)")
            st.dataframe(pd.read_csv(live), use_container_width=True, hide_index=True)
            st.caption("เฉลย: AI ร่างแล้วคนตรวจแก้ทุกแถว Agent ไม่เห็นเฉลยตอนอ่านภาพ "
                       "จุดที่ไม่ตรงทั้ง 15 จุดมาจากการตีความ ไม่ใช่การอ่านตัวเลขผิด รายละเอียดใน docs/results.md")
            errors = METRICS / f"evaluation_errors_{camp}.csv"
            if errors.exists():
                with st.expander("จุดที่ไม่ตรงเฉลย"):
                    st.dataframe(pd.read_csv(errors), use_container_width=True, hide_index=True)
        else:
            st.subheader(f"Blind test: Agent อ่านภาพจำลอง 60 ภาพ ({camp}, ก่อนคนตรวจ)")
            st.dataframe(pd.read_csv(live), use_container_width=True, hide_index=True)
            st.caption("ภาพจำลองอ่านง่ายกว่าหน้าจริง ตัวเลขนี้จึงเป็นขอบบนของความแม่นยำ ดูผลบนหน้าจริงได้ที่ชุดข้อมูลจริง")
    ev = load("evaluation")
    if not ev.empty:
        st.subheader("ความแม่นยำของ Agent เทียบ ground truth (ชุดข้อมูลเดิม, extractor จำลอง)")
    if ev.empty and not IS_REAL:
        st.info("รัน python src/evaluate.py เพื่อสร้างผลประเมิน")
    else:
        acc = ev[ev.unit == "%"] if "unit" in ev else ev
        st.dataframe(acc, use_container_width=True, hide_index=True)
        if "unit" in ev:
            t = ev[ev.unit == "min"].set_index("field")["value"]
            if len(t) == 2:
                a, m = st.columns(2)
                a.metric("Agent (นาที/ภาพ)", f"{t.iloc[0]:.2f}")
                m.metric("ทำมือ (นาที/ภาพ)", f"{t.iloc[1]:.2f}")
