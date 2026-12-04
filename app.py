"""Online Promonitor dashboard.

Reads only the files the agents wrote to data/output/ (synthetic demo) or
data_real/output/ (real-data pilot), so it runs without an API key (safe for
public deployment on Streamlit Community Cloud).

Run: streamlit run app.py
"""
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
GP_DEFAULT = {"shopee": 22.47, "lazada": 21.94, "tiktok": 24.08}
COST_DEFAULT = 180.0  # our product cost per unit (THB), example figure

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
    breadth = load("promo_breadth")
    if not breadth.empty:
        st.subheader("Promo Breadth: % ของรายการที่ร่วมโปร")
        b = breadth[(breadth.campaign_name == campaign) & breadth.brand.isin(picked)]
        st.bar_chart(b.set_index("brand")["promo_breadth_pct"])

with tab_calendar:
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
            st.caption("innisfree บน Shopee: ราคาเต็มคนเติมเอง และราคาขายเป็นราคาหลังโค้ดร้านค้า "
                       "เพราะหน้าสินค้าไม่แสดงราคาขีดฆ่า (ที่มา: data_real/manual_prices.csv)")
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
    st.caption("กรอกตัวเลขของแบรนด์เราเอง (GP คู่แข่งไม่เปิดเผย ใช้เฉพาะของเรา) ค่า GP เริ่มต้นเป็นอัตราที่ทีมตั้งไว้ ต้นทุนเริ่มต้นเป็นตัวอย่าง "
               "แก้บนหน้านี้ได้ แต่ค่าที่แก้จะไม่ถูกบันทึก ถ้าจะเปลี่ยนถาวรให้แก้ GP_DEFAULT / COST_DEFAULT ใน app.py")
    a, b = st.columns(2)
    list_price = a.number_input("ราคาเต็มของเรา (บาท)", min_value=1.0, value=590.0, step=10.0)
    cost = a.number_input("ต้นทุนสินค้าต่อชิ้น (บาท)", min_value=0.0, value=COST_DEFAULT, step=10.0)
    discount = b.slider("ส่วนลดที่จะให้ (%)", 0, 80, 30)
    st.markdown("**GP / ค่าธรรมเนียมรวมของแต่ละแพลตฟอร์ม (%)**")
    g = st.columns(3)
    gp = {p: g[i].number_input(p, min_value=0.0, max_value=60.0, value=GP_DEFAULT[p],
                               step=0.5, key=f"gp_{p}") for i, p in enumerate(PLATFORMS)}
    price = list_price * (1 - discount / 100)
    sim = pd.DataFrame({
        "platform": PLATFORMS,
        "ราคาขาย": [price] * 3,
        "ค่า GP": [price * gp[p] / 100 for p in PLATFORMS],
    })
    sim["เงินที่แบรนด์ได้รับต่อชิ้น"] = sim["ราคาขาย"] - sim["ค่า GP"]
    sim["กำไรต่อชิ้น"] = sim["เงินที่แบรนด์ได้รับต่อชิ้น"] - cost
    sim["margin_%"] = sim["กำไรต่อชิ้น"] / sim["ราคาขาย"] * 100
    st.dataframe(sim.set_index("platform").style.format("{:,.1f}"), use_container_width=True)
    best = sim.loc[sim["กำไรต่อชิ้น"].idxmax(), "platform"]
    st.info(f"ถ้าลด {discount}% เท่ากันทุกแพลตฟอร์ม {best} เหลือกำไรต่อชิ้นมากที่สุด")
    if (sim["กำไรต่อชิ้น"] < 0).any():
        st.error("ระดับส่วนลดนี้ขาดทุนในบางแพลตฟอร์ม")

    st.subheader("เทียบคู่แข่ง: ขายของราคาเต็ม 100 บาท แบรนด์เหลือเงินจริงกี่บาท")
    st.caption("แต่ละแท่งคือราคาเต็ม 100 บาท แบ่งเป็น ส่วนที่ลดราคาให้ลูกค้า, ค่า GP ที่จ่ายแพลตฟอร์ม "
               "และเงินที่เหลือเข้าแบรนด์ (ก่อนหักต้นทุนสินค้า) แถว “แบรนด์เรา” ใช้ส่วนลดและ GP ที่ตั้งใน simulator ด้านบน แท่งสีน้ำเงินยิ่งสั้น แปลว่าแบรนด์ยอมเสีย margin มาก "
               "เพื่อดันยอด ราคามาจากหน้าสินค้าจริงในแคมเปญที่เลือก ส่วน GP ใช้ค่าที่กรอกด้านบน "
               "สันนิษฐานว่าทุกแบรนด์จ่าย GP อัตราเดียวกัน (GP จริงของคู่แข่งไม่เปิดเผย) ใช้เทียบกันเองเท่านั้น "
               "ไม่ใช่กำไรจริงของคู่แข่ง")
    comp = extracted[(extracted.campaign_name == campaign) & extracted.brand.isin(picked)].copy()
    for col in ["list_price", "display_price", "shop_voucher_thb"]:
        comp[col] = pd.to_numeric(comp[col], errors="coerce")
    comp["effective_price"] = comp["display_price"] - comp["shop_voucher_thb"].fillna(0)
    manual_path = DATA.parent / "manual_prices.csv"  # human-entered fills, kept out of extracted.csv
    manual = pd.read_csv(manual_path).set_index("screenshot_file") if manual_path.exists() else None
    fill = pd.Series(False, index=comp.index)
    if manual is not None:
        fill = comp["screenshot_file"].isin(manual.index)
        for col in ["list_price", "effective_price"]:
            comp.loc[fill, col] = comp.loc[fill, col].fillna(comp.loc[fill, "screenshot_file"].map(manual[col]))
    gp_rate = comp["platform"].map(gp) / 100
    comp["ลดราคาไป"] = (1 - comp["effective_price"] / comp["list_price"]) * 100
    comp["จ่าย GP"] = comp["effective_price"] * gp_rate / comp["list_price"] * 100
    comp["เหลือเข้าแบรนด์"] = comp["effective_price"] * (1 - gp_rate) / comp["list_price"] * 100
    parts = ["ลดราคาไป", "จ่าย GP", "เหลือเข้าแบรนด์"]
    valid = comp.dropna(subset=parts)

    view = st.radio("ดูแพลตฟอร์ม", ["เฉลี่ยทุกแพลตฟอร์ม"] + PLATFORMS, horizontal=True, key="keep_platform")
    shown = valid if view == "เฉลี่ยทุกแพลตฟอร์ม" else valid[valid.platform == view]
    if shown.empty:
        st.info("ไม่มีรายการที่มีทั้งราคาเต็มและราคาขายในแคมเปญ/แบรนด์/แพลตฟอร์มที่เลือก")
    else:
        table = shown.groupby("brand")[parts].mean()
        our_gp = (sum(gp.values()) / len(gp) if view == "เฉลี่ยทุกแพลตฟอร์ม" else gp[view]) / 100
        table.loc["แบรนด์เรา"] = [discount, (100 - discount) * our_gp,
                                                 (100 - discount) * (1 - our_gp)]
        table = table.sort_values("เหลือเข้าแบรนด์")
        long = table.reset_index(names="brand").melt("brand", var_name="ส่วน", value_name="บาท")
        long["ลำดับ"] = long["ส่วน"].map({p: i for i, p in enumerate(parts)})
        chart = (alt.Chart(long).mark_bar()
                 .encode(y=alt.Y("brand:N", sort=list(table.index), title=None, axis=alt.Axis(labelLimit=220)),
                         x=alt.X("บาท:Q", stack="zero", scale=alt.Scale(domain=[0, 100]),
                                 title="จากราคาเต็ม 100 บาท"),
                         color=alt.Color("ส่วน:N", sort=parts,
                                         scale=alt.Scale(domain=parts, range=["#f4a261", "#bdbdbd", "#1f5fbf"]),
                                         legend=alt.Legend(orient="bottom", title=None)),
                         order=alt.Order("ลำดับ:Q"),
                         tooltip=["brand", "ส่วน", alt.Tooltip("บาท:Q", format=".1f")])
                 .properties(height=46 * len(table) + 40))
        st.altair_chart(chart, use_container_width=True)
        st.dataframe(table.rename(columns=lambda c: f"{c} (บาท)").style.format("{:,.1f}"),
                     use_container_width=True)
        rivals = table.drop(index="แบรนด์เรา")
        low = rivals["เหลือเข้าแบรนด์"].idxmin()
        r = rivals.loc[low]
        where = "เฉลี่ยทุกแพลตฟอร์ม" if view == "เฉลี่ยทุกแพลตฟอร์ม" else f"บน {view}"
        st.info(f"{low} ({where}): ขายของราคาเต็ม 100 บาท ลดราคาไป {r['ลดราคาไป']:.0f} บาท "
                f"จ่าย GP {r['จ่าย GP']:.0f} บาท เหลือเข้าแบรนด์ {r['เหลือเข้าแบรนด์']:.0f} บาท "
                f"น้อยที่สุดในกลุ่ม แปลว่าอาจยอมเสีย margin มากที่สุดเพื่อดันยอด "
                f"(แบรนด์เราตามที่ตั้งด้านบนเหลือ {table.loc['แบรนด์เรา', 'เหลือเข้าแบรนด์']:.0f} บาท)")
        used = comp[fill & comp.index.isin(shown.index)]
        if len(used):
            st.caption(f"มี {len(used)} รายการที่คนเติมราคาเอง ({', '.join(sorted(used.brand.unique()))} บน "
                       f"{', '.join(sorted(used.platform.unique()))}): ราคาเต็มกรอกเอง เพราะหน้าสินค้าไม่แสดงราคาขีดฆ่า "
                       f"ราคาขายใช้ราคาหลังโค้ดร้านค้าในภาพ ที่มาอยู่ใน {manual_path.parent.name}/manual_prices.csv")
        missing = len(comp) - len(valid)
        if missing:
            st.caption(f"ไม่นับ {missing} รายการที่ไม่เห็นราคาเต็มหรือราคาขายใน screenshot")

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
